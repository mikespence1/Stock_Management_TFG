"""GivingFlow prototype. PostgreSQL in Compose; explicit SQLite mode for local QA."""
import hashlib
import hmac
import io
import os
import re
import secrets
import uuid
from threading import BoundedSemaphore
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path
from typing import Annotated, Literal, get_args
from urllib.parse import urlparse

import qrcode
import httpx
import qrcode.image.svg
from fastapi import BackgroundTasks, Depends, FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator
from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, LargeBinary, String, create_engine, delete, event, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker
from sqlalchemy.orm.exc import StaleDataError
from .privacy import migrate_private_records
from . import photo_ai, retail_lookup, thank_you

ROOT = Path(__file__).resolve().parent
UPLOADS = ROOT / 'uploads'
UPLOADS.mkdir(exist_ok=True)
DATABASE_URL = os.getenv('DATABASE_URL', f'sqlite:///{ROOT / "prototype.db"}')
RESALE_TYPES = {'clothing', 'book', 'ornament', 'jewellery', 'shoes', 'bag', 'belt', 'scarf', 'watch', 'luxury'}
engine = create_engine(DATABASE_URL, **({'connect_args': {'check_same_thread': False}} if DATABASE_URL.startswith('sqlite') else {'pool_pre_ping': True}))
if DATABASE_URL.startswith('sqlite'):
    @event.listens_for(engine, 'connect')
    def sqlite_fk(connection, _):
        connection.execute('PRAGMA foreign_keys=ON')
SessionLocal = sessionmaker(engine, expire_on_commit=False)

def now():
    return datetime.now(timezone.utc)

def uid():
    return str(uuid.uuid4())

def ref(prefix):
    return f'{prefix}-{uuid.uuid4().hex[:10].upper()}'

class Base(DeclarativeBase):
    pass

class Cause(Base):
    __tablename__ = 'causes'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    archived: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text('false'))
    name: Mapped[str] = mapped_column(String)
    description: Mapped[str] = mapped_column(String, default='')

class Donor(Base):
    __tablename__ = 'donors'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    archived: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text('false'))
    name: Mapped[str] = mapped_column(String)
    email: Mapped[str] = mapped_column(String, default='')
    phone: Mapped[str] = mapped_column(String, default='')
    nationality: Mapped[str] = mapped_column(String, default='')
    contact_preference: Mapped[str] = mapped_column(String, default='none')
    cause_ids: Mapped[list] = mapped_column(JSON, default=list)

class Customer(Base):
    __tablename__ = 'customers'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    archived: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text('false'))
    name: Mapped[str] = mapped_column(String)
    email: Mapped[str] = mapped_column(String, default='')
    phone: Mapped[str] = mapped_column(String, default='')
    contact_preference: Mapped[str] = mapped_column(String, default='none', server_default='none')

class Donation(Base):
    __tablename__ = 'donations'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    reference: Mapped[str] = mapped_column(String, unique=True, default=lambda: ref('BAG'))
    warehouse_hidden: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text('false'))
    donor_id: Mapped[str | None] = mapped_column(String, nullable=True)
    anonymous: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String, default='received')
    location: Mapped[str] = mapped_column(String, default='Shop reception')
    dropoff_location: Mapped[str | None] = mapped_column(String)
    donation_type: Mapped[str | None] = mapped_column(String)
    package_count: Mapped[int] = mapped_column(Integer, default=1, server_default=text('1'))
    declaration_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    terms_version: Mapped[str | None] = mapped_column(String)
    inbound_kg: Mapped[float | None]
    item_count: Mapped[int | None]
    route_weights_kg: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    version: Mapped[int] = mapped_column(Integer, default=1)
    __mapper_args__ = {'version_id_col': version}

class DonationPrivate(Base):
    __tablename__ = 'donation_private'
    donation_id: Mapped[str] = mapped_column(String, primary_key=True)
    signature_name: Mapped[str | None] = mapped_column(String(120))
    notes: Mapped[str] = mapped_column(String, default='')

PII_MODELS = (Donor, Customer, DonationPrivate)
PII_DATABASE_URL = os.getenv('PII_DATABASE_URL', '').strip()
pii_engine = create_engine(PII_DATABASE_URL, pool_pre_ping=True, hide_parameters=True) if PII_DATABASE_URL else None
if pii_engine is not None:
    if pii_engine.url == engine.url:
        raise RuntimeError('PII_DATABASE_URL must use a separate database.')
    SessionLocal.configure(binds={model: pii_engine for model in PII_MODELS})

class Item(Base):
    __tablename__ = 'items'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    archived: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text('false'))
    reference: Mapped[str] = mapped_column(String, unique=True, default=lambda: ref('ITM'))
    donation_id: Mapped[str] = mapped_column(ForeignKey('donations.id'), index=True)
    category: Mapped[str] = mapped_column(String)
    item_type: Mapped[str] = mapped_column(String)
    title: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String)
    location: Mapped[str] = mapped_column(String, default='')
    cause_id: Mapped[str | None] = mapped_column(ForeignKey('causes.id'), nullable=True)
    listed_online: Mapped[bool] = mapped_column(Boolean, default=False)
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    label_svg: Mapped[str | None] = mapped_column(String, deferred=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    version: Mapped[int] = mapped_column(Integer, default=1)
    __mapper_args__ = {'version_id_col': version}

class Sale(Base):
    __tablename__ = 'sales'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    item_id: Mapped[str] = mapped_column(ForeignKey('items.id'), unique=True)
    customer_id: Mapped[str | None] = mapped_column(String, nullable=True)
    amount_minor: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String, default='AED')
    location: Mapped[str | None] = mapped_column(String)
    cause_id: Mapped[str | None] = mapped_column(ForeignKey('causes.id'), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class ReservedProductLabel(Base):
    __tablename__ = 'reserved_product_labels'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    reference: Mapped[str] = mapped_column(String, unique=True, default=lambda: ref('ITM'))
    svg: Mapped[str] = mapped_column(String)

class ItemPhoto(Base):
    __tablename__ = 'item_photos'
    filename: Mapped[str] = mapped_column(String, primary_key=True)
    donation_id: Mapped[str] = mapped_column(ForeignKey('donations.id'), index=True)
    item_id: Mapped[str | None] = mapped_column(ForeignKey('items.id'), nullable=True, index=True)
    content: Mapped[bytes] = mapped_column(LargeBinary)
    media_type: Mapped[str] = mapped_column(String, default='image/jpeg')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class Event(Base):
    __tablename__ = 'events'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    entity_id: Mapped[str] = mapped_column(String, index=True)
    message: Mapped[str] = mapped_column(String)
    actor: Mapped[str] = mapped_column(String)
    snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class Staff(Base):
    __tablename__ = 'staff'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    email: Mapped[str] = mapped_column(String, unique=True)
    name: Mapped[str] = mapped_column(String)
    title: Mapped[str] = mapped_column(String, default='', server_default='')
    password: Mapped[str] = mapped_column(String)
    role: Mapped[str] = mapped_column(String, default='user', server_default='user')

class LoginSession(Base):
    __tablename__ = 'sessions'
    token_hash: Mapped[str] = mapped_column(String, primary_key=True)
    staff_id: Mapped[str] = mapped_column(ForeignKey('staff.id'))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 260000).hex()
    return f'{salt}${digest}'

def record(db, entity_id, message, actor):
    item = db.get(Item, entity_id)
    snapshot = {'category': item.category, 'status': item.status, 'location': item.location, 'details': item.details} if item else {}
    db.add(Event(entity_id=entity_id, message=message, actor=actor, snapshot=snapshot))

def get_db():
    with SessionLocal() as db:
        yield db

SESSION_LIFETIME = timedelta(days=7)
PERSISTENT_SESSION_EXPIRY = datetime.max.replace(tzinfo=timezone.utc)

def demo_enabled():
    return os.getenv('SEED_DEMO_DATA', 'true').lower() == 'true'

def persistent_sessions_enabled():
    return os.getenv('STAFF_PERSISTENT_SESSIONS', 'false').lower() == 'true'

def authenticated_session(request: Request, db: Session):
    token = request.cookies.get('givingflow_session', '')
    session = db.get(LoginSession, hashlib.sha256(token.encode()).hexdigest()) if token else None
    if not session:
        raise HTTPException(401, 'Please sign in to continue.')
    expiry = session.expires_at.replace(tzinfo=timezone.utc)
    if expiry < now() or (expiry == PERSISTENT_SESSION_EXPIRY and not persistent_sessions_enabled()):
        raise HTTPException(401, 'Please sign in to continue.')
    return session


def staff_user(request: Request, db: Session = Depends(get_db)):
    staff = db.get(Staff, authenticated_session(request, db).staff_id)
    if staff is None:
        raise HTTPException(401, 'Please sign in to continue.')
    return staff


def admin_user(staff: Staff = Depends(staff_user)):
    if staff.role != 'admin':
        raise HTTPException(403, 'Administrator access required.')
    return staff


def staff_details(staff: Staff):
    return {'id': staff.id, 'name': staff.name, 'email': staff.email, 'title': staff.title, 'role': staff.role}


def set_session_cookie(response: Response, token: str):
    lifetime = timedelta(days=365) if persistent_sessions_enabled() else SESSION_LIFETIME
    response.set_cookie('givingflow_session', token, httponly=True,
                        secure=os.getenv('COOKIE_SECURE') == 'true', samesite='strict',
                        max_age=int(lifetime.total_seconds()))

class DonorInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: EmailStr | None = None
    phone: str = Field(default='', max_length=40)
    nationality: str = Field(default='', max_length=100)
    contact_preference: Literal['none', 'email', 'phone'] = 'none'
    cause_ids: list[str] = Field(default_factory=list, max_length=30)

    @model_validator(mode='after')
    def contact_details(self):
        if not self.name.strip():
            raise ValueError('Enter the donor name.')
        if self.contact_preference == 'email' and not self.email:
            raise ValueError('Email contact requires an email address.')
        if self.contact_preference == 'phone' and not self.phone.strip():
            raise ValueError('Phone contact requires a phone number.')
        return self

DropoffLocation = Literal['Sustainability Hub', 'Times Square', 'DIP', 'The Palm']

class DonationInput(BaseModel):
    anonymous: bool = False
    donor: DonorInput | None = None
    donor_id: str | None = None
    location: DropoffLocation | None = None
    donation_type: Literal['Clothing', 'Accessories & Footwear', 'Luxury Pieces', 'Books', 'Recyclable Textiles'] | None = None
    notes: str = Field(default='', max_length=1000)
    package_count: int = Field(default=1, ge=1, le=100)
    accepted_declaration: bool | None = None
    signature_name: str = Field(default='', max_length=120)
    terms_version: str | None = None

    @model_validator(mode='after')
    def identity(self):
        if not self.anonymous and not (self.donor or self.donor_id):
            raise ValueError('Enter donor details or select anonymous.')
        if self.anonymous:
            self.donor = self.donor_id = None
        elif self.donor and self.donor_id:
            raise ValueError('Choose an existing donor or enter a new donor.')
        return self

class Material(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    percent: float = Field(gt=0, le=100)

class ItemInput(BaseModel):
    donation_id: str
    category: Literal['Re-sale', 'Donate', 'Mend', 'Clean', 'Dispose']
    item_type: Literal['clothing', 'book', 'shoes', 'hat', 'jewellery', 'ornament', 'homeware', 'toy', 'bag', 'other', 'belt', 'scarf', 'watch', 'luxury', 'textiles'] = 'clothing'
    title: str = Field(default='', max_length=200)
    location: str = Field(default='', max_length=120)
    cause_id: str | None = None
    listed_online: bool = False
    condition: Literal['excellent', 'very good', 'good', 'fair'] | None = None
    brand: str = Field(default='', max_length=120)
    author: str = Field(default='', max_length=160)
    photos: list[str] = Field(default_factory=list, max_length=3)
    materials: list[Material] = Field(default_factory=list, max_length=20)
    destination: str = Field(default='', max_length=160)
    disposal_method: str = Field(default='', max_length=160)
    notes: str = Field(default='', max_length=1000)
    asking_price_minor: int | None = Field(default=None, gt=0, le=100000000)
    original_retail_fils: int | None = Field(default=None, gt=0, le=100000000)
    retail_source_url: str | None = Field(default=None, max_length=2000)
    retail_price_basis: Literal['exact', 'average'] | None = None
    resale_rrp_percent: float | None = Field(default=None, ge=.01, le=100)
    luxury: bool | None = None
    reserved_label: str = Field(default='', max_length=500)
    description: str = Field(default='', max_length=500)
    title_part: str = Field(default='', max_length=60)
    colour: str = Field(default='', max_length=40)
    materials_unknown: bool = False
    piece_count: int | None = Field(default=None, gt=0, le=1000000)
    weight_kg: float | None = Field(default=None, gt=0, le=100000)

    @field_validator('retail_source_url')
    @classmethod
    def validate_retail_source(cls, value):
        if value is not None and not retail_lookup.source_url(value):
            raise ValueError('Use a valid HTTP or HTTPS retail source link.')
        return value

    @model_validator(mode='after')
    def category_fields(self):
        if self.category != 'Re-sale' or self.original_retail_fils is None:
            self.retail_source_url = self.retail_price_basis = self.resale_rrp_percent = None
        if self.category != 'Re-sale':
            self.luxury = None
        if self.piece_count is not None or self.weight_kg is not None:
            if self.category != 'Dispose' or self.piece_count is None or self.weight_kg is None:
                raise ValueError('For recycling, enter both the item count and the weight in kg.')
        if not self.item_type.strip():
            raise ValueError('Choose an item type.')
        if self.item_type == 'toy' and self.category != 'Dispose':
            raise ValueError('Toys are not accepted for donation, resale or service.')
        if self.category == 'Donate' and self.item_type in {'hat', 'ornament', 'homeware', 'other'}:
            raise ValueError('Choose an item type accepted for donation.')
        if self.item_type == 'luxury' and not self.notes.strip():
            raise ValueError('Describe the luxury or high-value item in the notes.')
        if self.item_type == 'textiles' and (
            self.category not in {'Donate', 'Dispose'}
            or (self.category == 'Dispose' and self.disposal_method != 'Textile recycling')
        ):
            raise ValueError('Bag and mark worn textiles separately for textile recycling.')
        if self.category == 'Donate' and self.item_type in {'book', 'clothing'} and self.condition == 'fair':
            raise ValueError('Donate books in good condition and gently used clothing.')
        if self.category == 'Re-sale':
            if self.item_type not in RESALE_TYPES:
                raise ValueError('Choose an eligible item type for resale.')
            if not self.condition or not self.location.strip():
                raise ValueError('Resale requires condition and a storage location.')
            if self.asking_price_minor and self.condition not in (
                {'excellent', 'very good', 'good'} if self.item_type == 'luxury' else {'excellent'}
            ):
                raise ValueError('Priced resale stock must be in excellent condition, or at least good for luxury.')
            if not self.title.strip():
                raise ValueError('Enter the item or book title.')
            if self.item_type == 'clothing':
                if not self.brand.strip() or len(self.photos) != 3 or len(set(self.photos)) != 3:
                    raise ValueError('Clothing requires a brand and three different photos.')
                if self.materials_unknown and self.materials:
                    raise ValueError('Choose either a recorded composition or Material not known.')
                if not self.materials_unknown and (not self.materials or abs(sum(m.percent for m in self.materials) - 100) > .01):
                    raise ValueError('Material percentages must total 100%.')
            elif self.item_type == 'book' and not self.author.strip():
                raise ValueError('Books require an author.')
        elif self.category in ['Donate', 'Mend', 'Clean'] and not self.destination.strip():
            raise ValueError('Enter the recipient or service destination.')
        elif self.category == 'Dispose' and not self.disposal_method.strip():
            raise ValueError('Record how the item will be discarded.')
        if self.category != 'Re-sale':
            self.listed_online = False
        return self

class InventoryEdit(BaseModel):
    version: int
    title: str = Field(min_length=1, max_length=200)
    location: str = Field(min_length=1, max_length=120)
    notes: str | None = Field(default=None, max_length=1000)
    brand: str | None = Field(default=None, max_length=120)
    author: str | None = Field(default=None, max_length=160)
    asking_price_minor: int | None = Field(default=None, gt=0, le=100000000)


class InventoryDelete(BaseModel):
    version: int
    confirmation: Literal['DELETE']


class ActionInput(BaseModel):
    action: str
    version: int
    location: str = Field(default='', max_length=160)
    notes: str = Field(default='', max_length=1000)
    inbound_kg: float | None = Field(default=None, gt=0, le=100000)
    item_count: int | None = Field(default=None, ge=0, le=1000000)
    route_weights_kg: dict[Literal['Outlet', 'Donate', 'Recycle', 'Dispose'], Annotated[float, Field(gt=0, le=100000)]] = Field(default_factory=dict)

class SaleInput(BaseModel):
    version: int
    amount_minor: int = Field(gt=0, le=100000000)
    currency: Literal['AED'] = 'AED'
    customer_id: str | None = None
    location: DropoffLocation | Literal['Online'] | None = None

class CustomerInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: EmailStr | None = None
    phone: str = Field(default='', max_length=40)
    contact_preference: Literal['none', 'email', 'phone'] = 'none'

    @model_validator(mode='after')
    def contact_details(self):
        if self.contact_preference == 'email' and not self.email:
            raise ValueError('Email contact requires an email address.')
        if self.contact_preference == 'phone' and not self.phone.strip():
            raise ValueError('Phone contact requires a phone number.')
        return self

class CauseInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default='', max_length=500)

def obj(row, staff=None):
    values = {c.name: getattr(row, c.name) for c in row.__table__.columns if c.name not in {'password', 'label_svg'}}
    if staff is not None and staff.role != 'admin':
        values.pop('cause_id', None)
        values.pop('cause_ids', None)
    return {key: value.replace(tzinfo=timezone.utc) if isinstance(value, datetime) and value.tzinfo is None else value for key, value in values.items()}

def donation_record(donation, private=None):
    return {**obj(donation), 'notes': private.notes if private else '',
            'signature_name': private.signature_name if private else None}

def require(db, model, key):
    row = db.get(model, key)
    if not row:
        raise HTTPException(404, 'Record not found.')
    return row

def require_active_item(db, key):
    item = require(db, Item, key)
    if item.archived:
        raise HTTPException(404, 'This inventory item was deleted.')
    return item


def commit(db):
    try:
        db.commit()
    except StaleDataError:
        db.rollback()
        raise HTTPException(409, 'Another staff member updated this record. Refresh and try again.')

def check_version(row, version):
    if row.version != version:
        raise HTTPException(409, 'This record has changed. Refresh before continuing.')

def configured_cause_id(db):
    cause_id = os.getenv('ACTIVE_CAUSE_ID', '').strip()
    cause = db.get(Cause, cause_id) if cause_id else None
    return cause.id if cause and not cause.archived else ''


def default_cause_id(db):
    return db.scalar(select(Cause.id).where(Cause.name == 'Gulf for Good', Cause.archived.is_(False))
                     .order_by(Cause.id).limit(1))


def apply_item(db, item, data, staff):
    if staff.role != 'admin':
        if data.cause_id is not None:
            raise HTTPException(403, 'Only Admin can assign causes.')
        data.cause_id = item.cause_id
    if data.category == 'Re-sale':
        data.cause_id = configured_cause_id(db) or data.cause_id or default_cause_id(db)
        if not data.cause_id and staff.role == 'admin':
            raise HTTPException(422, 'Choose a cause for the resale item.')
    if data.cause_id:
        cause = require(db, Cause, data.cause_id)
        if cause.archived and item.cause_id != cause.id:
            raise HTTPException(422, 'Choose an active cause.')
    for photo in data.photos:
        saved = db.get(ItemPhoto, photo)
        if not saved or saved.donation_id != data.donation_id:
            raise HTTPException(422, 'Each photo must belong to this donation bag.')
        if saved.item_id and saved.item_id != item.id:
            raise HTTPException(422, 'This photo already belongs to another item.')
    item.category, item.item_type = data.category, data.item_type
    item.title = data.title.strip() or data.item_type.capitalize()
    item.location = data.location.strip() or data.destination.strip() or 'Warehouse'
    item.cause_id, item.listed_online = data.cause_id, data.listed_online
    item.status = {'Re-sale': 'available', 'Donate': 'awaiting_donation', 'Mend': 'awaiting_service', 'Clean': 'awaiting_service', 'Dispose': 'awaiting_disposal'}[data.category]
    item.details = data.model_dump(exclude={'donation_id', 'category', 'item_type', 'title', 'location', 'cause_id', 'listed_online', 'reserved_label'})

def bind_photos(db, item):
    for filename in item.details.get('photos', []):
        photo = db.get(ItemPhoto, filename)
        photo.item_id = item.id

def enforce_resale_policy(db):
    for item in db.scalars(select(Item).where(Item.category == 'Re-sale', Item.status == 'available', Item.archived.is_(False))).all():
        if item.item_type not in RESALE_TYPES:
            item.status, item.listed_online = 'awaiting_sort', False
            record(db, item.id, 'Resale policy updated · Choose Donate, Mend, Clean or Dispose for this item type', 'System')

def normalize_demo_sale_currency(db):
    # Correct fictional sample data only; never perform an implicit FX conversion.
    demo_ids = select(Event.entity_id).where(Event.message == 'Sold · Demo transaction')
    for sale in db.scalars(select(Sale).where(Sale.currency != 'AED', Sale.item_id.in_(demo_ids))).all():
        sale.currency = 'AED'
        record(db, sale.item_id, 'Fictional demo price updated to AED; numeric amount unchanged', 'System')

@asynccontextmanager
async def lifespan(app):
    private_tables = [model.__table__ for model in PII_MODELS]
    Base.metadata.create_all(engine, tables=[table for table in Base.metadata.sorted_tables if pii_engine is None or table not in private_tables])
    if pii_engine is not None:
        Base.metadata.create_all(pii_engine, tables=private_tables)
    # Additive migration for early prototype installs; no existing data is removed.
    schema = engine.get_execution_options().get('schema_translate_map', {}).get(None)
    additions = {
        'staff': {'title': "VARCHAR NOT NULL DEFAULT ''", 'role': "VARCHAR NOT NULL DEFAULT 'user'"},
        'causes': {'archived': 'BOOLEAN NOT NULL DEFAULT FALSE'},
        'donors': {'archived': 'BOOLEAN NOT NULL DEFAULT FALSE'},
        'customers': {
            'archived': 'BOOLEAN NOT NULL DEFAULT FALSE',
            'contact_preference': "VARCHAR NOT NULL DEFAULT 'none'",
        },
        'events': {'snapshot': "JSON NOT NULL DEFAULT '{}'"},
        'donations': {'dropoff_location': 'VARCHAR', 'donation_type': 'VARCHAR',
                      'package_count': 'INTEGER NOT NULL DEFAULT 1', 'declaration_at': 'TIMESTAMP',
                      'terms_version': 'VARCHAR', 'inbound_kg': 'FLOAT', 'item_count': 'INTEGER',
                      'route_weights_kg': 'JSON', 'warehouse_hidden': 'BOOLEAN NOT NULL DEFAULT FALSE'},
        'items': {'label_svg': 'TEXT', 'archived': 'BOOLEAN NOT NULL DEFAULT FALSE'},
        'sales': {'location': 'VARCHAR'},
    }
    with engine.begin() as connection:
        inspector = inspect(connection)
        for table, columns in additions.items():
            if pii_engine is not None and table in {'donors', 'customers'}:
                continue
            existing = {column['name'] for column in inspector.get_columns(table, schema=schema)}
            qualified = f'{engine.dialect.identifier_preparer.quote(schema)}.{table}' if schema else table
            for name, definition in columns.items():
                if name not in existing:
                    connection.execute(text(f'ALTER TABLE {qualified} ADD COLUMN {name} {definition}'))
    migrate_private_records(engine, pii_engine, private_tables[:2], DonationPrivate.__table__)
    from .seed import seed
    with SessionLocal() as db:
        if demo_enabled():
            seed(db)
        enforce_resale_policy(db)
        normalize_demo_sale_currency(db)
        # Import existing file-based photos once, preserving all existing item URLs.
        for item in db.scalars(select(Item)).all():
            migrated = []
            for filename in item.details.get('photos', []):
                path = UPLOADS / filename
                saved = db.get(ItemPhoto, filename)
                # Old demo items reused illustration files. Give each its own DB photo.
                if saved and saved.item_id != item.id:
                    filename = f'{item.id}-{filename}'
                    if not db.get(ItemPhoto, filename):
                        db.add(ItemPhoto(filename=filename, donation_id=item.donation_id, item_id=item.id, content=saved.content, media_type=saved.media_type))
                elif not saved and Path(filename).name == filename and path.is_file():
                    media_type = 'image/svg+xml' if path.suffix == '.svg' else 'image/jpeg'
                    db.add(ItemPhoto(filename=filename, donation_id=item.donation_id, item_id=item.id, content=path.read_bytes(), media_type=media_type))
                migrated.append(filename)
            if migrated != item.details.get('photos', []):
                item.details = {**item.details, 'photos': migrated}
        db.commit()
    yield

app = FastAPI(title='Thrift for Good API', version='0.1.0', lifespan=lifespan)

@app.exception_handler(StaleDataError)
async def stale_update(request, exc):
    return JSONResponse(status_code=409, content={'detail': 'Another staff member changed this record. Refresh and try again.'})

@app.middleware('http')
async def origin_check(request, call_next):
    origin = request.headers.get('origin')
    if request.method in ['POST', 'PUT', 'PATCH', 'DELETE'] and origin:
        if urlparse(origin).netloc != request.headers.get('host'):
            return Response('Origin is not allowed.', status_code=403)
    response = await call_next(request)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'same-origin'
    if request.url.path.startswith('/api'):
        response.headers['Cache-Control'] = 'no-store'
    elif request.url.path in ('/android', '/android/download'):
        response.headers['Cache-Control'] = 'no-cache'
    return response

class LoginInput(BaseModel):
    email: str
    password: str

class StaffPasswordInput(BaseModel):
    password: str = Field(min_length=12, max_length=256, pattern=r'\S')


class StaffIdentityInput(BaseModel):
    username: str = Field(min_length=2, max_length=120)
    name: str = Field(min_length=1, max_length=120)

    def normalized_identity(self):
        username, name = self.username.strip().lower(), self.name.strip()
        if not name or not re.fullmatch(r'[a-z0-9][a-z0-9._+@-]{1,119}', username):
            raise HTTPException(422, 'Enter a display name and a username using letters, numbers, dots, underscores, +, @, or hyphens.')
        return username, name


class StaffAccountInput(StaffIdentityInput, StaffPasswordInput):
    role: Literal['user', 'admin'] = 'user'


def save_staff_account(db, account):
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, 'This username is already in use.')
    return staff_details(account)


@app.get('/api/staff')
def list_staff(admin=Depends(admin_user), db: Session = Depends(get_db)):
    return [staff_details(account) for account in db.scalars(select(Staff).order_by(Staff.email))]


@app.post('/api/staff', status_code=201)
def create_staff(data: StaffAccountInput, admin=Depends(admin_user), db: Session = Depends(get_db)):
    username, name = data.normalized_identity()
    account = Staff(email=username, name=name, role=data.role, password=password_hash(data.password))
    db.add(account)
    return save_staff_account(db, account)


@app.put('/api/staff/{key}')
def edit_staff(data: StaffIdentityInput, key: str, admin=Depends(admin_user), db: Session = Depends(get_db)):
    account = require(db, Staff, key)
    account.email, account.name = data.normalized_identity()
    return save_staff_account(db, account)


@app.put('/api/staff/{key}/password')
def reset_staff_password(key: str, data: StaffPasswordInput, admin=Depends(admin_user), db: Session = Depends(get_db)):
    account = db.scalar(select(Staff).where(Staff.id == key).with_for_update())
    if account is None:
        raise HTTPException(404, 'Account not found.')
    account.password = password_hash(data.password)
    db.execute(delete(LoginSession).where(LoginSession.staff_id == key))
    db.commit()
    return {'ok': True, 'signed_out': key == admin.id}


@app.delete('/api/staff/{key}')
def delete_staff(key: str, admin=Depends(admin_user), db: Session = Depends(get_db)):
    account = db.scalar(select(Staff).where(Staff.id == key).with_for_update())
    if account is None:
        raise HTTPException(404, 'Account not found.')
    if account.role == 'admin':
        raise HTTPException(403, 'Administrator accounts cannot be deleted.')
    db.execute(delete(LoginSession).where(LoginSession.staff_id == key))
    db.delete(account)
    db.commit()
    return {'ok': True}


login_attempts = {}

@app.post('/api/login')
def login(data: LoginInput, request: Request, response: Response, db: Session = Depends(get_db)):
    key = request.client.host if request.client else 'local'
    attempts = [t for t in login_attempts.get(key, []) if t > now() - timedelta(minutes=10)]
    if len(attempts) >= 20:
        raise HTTPException(429, 'Too many attempts. Try again in ten minutes.')
    staff = db.scalar(select(Staff).where(Staff.email == data.email.strip().lower()).with_for_update())
    if not staff or not hmac.compare_digest(staff.password, password_hash(data.password, staff.password.split('$')[0])):
        login_attempts[key] = attempts + [now()]
        raise HTTPException(401, 'Username or password is incorrect.')
    login_attempts.pop(key, None)
    token = secrets.token_urlsafe(48)
    expires_at = PERSISTENT_SESSION_EXPIRY if persistent_sessions_enabled() else now() + SESSION_LIFETIME
    db.add(LoginSession(token_hash=hashlib.sha256(token.encode()).hexdigest(), staff_id=staff.id, expires_at=expires_at))
    db.commit()
    set_session_cookie(response, token)
    return staff_details(staff)

@app.post('/api/session/refresh')
def refresh_session(request: Request, response: Response, db: Session = Depends(get_db)):
    session = authenticated_session(request, db)
    if session.expires_at.replace(tzinfo=timezone.utc) == PERSISTENT_SESSION_EXPIRY:
        set_session_cookie(response, request.cookies['givingflow_session'])
        return {'ok': True}
    expires_at = now() + SESSION_LIFETIME
    if session.expires_at.replace(tzinfo=timezone.utc) <= expires_at - timedelta(hours=1):
        session.expires_at = expires_at
        db.commit()
        set_session_cookie(response, request.cookies['givingflow_session'])
    return {'ok': True}


@app.post('/api/logout')
def logout(request: Request, response: Response, staff=Depends(staff_user), db: Session = Depends(get_db)):
    token_hash = hashlib.sha256(request.cookies.get('givingflow_session', '').encode()).hexdigest()
    session = db.get(LoginSession, token_hash)
    if session:
        db.delete(session)
        db.commit()
    response.delete_cookie('givingflow_session')
    return {'ok': True, 'signed_out': True}

@app.get('/api/health')
def health(db: Session = Depends(get_db)):
    db.execute(select(1))
    if pii_engine is not None:
        with pii_engine.connect() as connection:
            connection.execute(select(1))
    return {'status': 'ok', 'database': engine.dialect.name}

@app.get('/api/sign-in-config')
def sign_in_config():
    return {'demo': demo_enabled()}

@app.get('/api/bootstrap')
def bootstrap(staff=Depends(staff_user), db: Session = Depends(get_db)):
    result = {key: [obj(r, staff) for r in db.scalars(select(model)).all()] for key, model in [('donors', Donor), ('customers', Customer), ('donations', Donation), ('items', Item), ('causes', Cause), ('sales', Sale), ('events', Event)]}
    result['staff'] = staff_details(staff)
    if staff.role != 'admin':
        for collection, fields in [('donors', ('id', 'name', 'email', 'contact_preference', 'archived')),
                                   ('customers', ('id', 'name', 'archived'))]:
            result[collection] = [{field: row[field] for field in fields} for row in result[collection]]
    result['database'] = engine.dialect.name
    result['public_base_url'] = os.getenv('PUBLIC_BASE_URL', 'http://localhost:8000')
    result['donation_terms'] = donation_terms_config()
    result['causes'] = result['causes'] if staff.role == 'admin' else []
    if staff.role == 'admin':
        result['active_cause_id'] = configured_cause_id(db)
        result['default_cause_id'] = default_cause_id(db)
    result['shopify_pos_only'] = shopify_pos_only()
    photo_provider = photo_ai.settings() if pii_engine is not None else None
    result['photo_ai_available'] = photo_provider is not None
    result['photo_ai_local_model'] = photo_provider.model if isinstance(photo_provider, photo_ai.LocalVision) else None
    result['photo_ai_chatgpt_import'] = pii_engine is not None
    result['retail_lookup_available'] = retail_lookup.enabled()
    private_fields = {row.donation_id: row for row in db.scalars(select(DonationPrivate))}
    for donation in result['donations']:
        row = private_fields.get(donation['id'])
        donation.update(notes=row.notes if row else '', signature_name=row.signature_name if row else None)
    return result

def donation_terms_config():
    body = os.getenv('DONATION_TERMS_TEXT', '').strip()
    version = os.getenv('DONATION_TERMS_VERSION', '').strip()
    return {'text': body, 'version': version} if body and version else None

def shopify_pos_only():
    return os.getenv('SHOPIFY_POS_ONLY', '').lower() == 'true'

@app.post('/api/donations', status_code=201)
def create_donation(data: DonationInput, background_tasks: BackgroundTasks, staff=Depends(staff_user), db: Session = Depends(get_db)):
    terms = donation_terms_config()
    signature_name = ' '.join(data.signature_name.split())
    if signature_name and (data.anonymous or not data.accepted_declaration or not terms):
        raise HTTPException(422, 'A typed signature requires a named donation and acceptance of the current terms.')
    if data.accepted_declaration is False or (terms and (
        not data.accepted_declaration or data.terms_version != terms['version']
    )):
        raise HTTPException(422, 'Confirm the declaration and accept the current donation terms.')
    donor_id = data.donor_id
    if data.donor_id:
        donor = require(db, Donor, data.donor_id)
        if donor.archived:
            raise HTTPException(422, 'Choose an active donor.')
    elif data.donor:
        if data.donor.cause_ids and staff.role != 'admin':
            raise HTTPException(403, 'Only Admin can assign causes.')
        for cause_id in data.donor.cause_ids:
            if require(db, Cause, cause_id).archived:
                raise HTTPException(422, 'Choose an active cause.')
        donor = Donor(id=uid(), **data.donor.model_dump())
        donor.email = str(data.donor.email or '')
        donor_id = donor.id
    else:
        donor = None
    donation = Donation(
        id=uid(), donor_id=donor_id, anonymous=data.anonymous,
        location=data.location or 'Shop reception', dropoff_location=data.location,
        donation_type=data.donation_type, package_count=data.package_count,
        declaration_at=now() if data.accepted_declaration else None,
        terms_version=terms['version'] if terms else None,
    )
    private = DonationPrivate(donation_id=donation.id, signature_name=signature_name or None, notes=data.notes) if signature_name or data.notes else None
    private_rows = [row for row in (donor if data.donor else None, private) if row is not None]
    if pii_engine is not None and private_rows:
        # Make private records durable before publishing the operational references.
        with Session(pii_engine, expire_on_commit=False) as private_session:
            private_session.add_all(private_rows)
            private_session.commit()
    else:
        db.add_all(private_rows)
    db.add(donation)
    db.flush()
    record(db, donation.id, f'Donation received at {donation.location}', staff.name)
    db.commit()
    if not donation.anonymous and donor and donor.email and not donor.archived:
        background_tasks.add_task(thank_you.send, donor.email, 'donation')
    return donation_record(donation, private)

@app.post('/api/donations/{key}/action')
def donation_action(key: str, data: ActionInput, staff=Depends(staff_user), db: Session = Depends(get_db)):
    donation = require(db, Donation, key)
    check_version(donation, data.version)
    transitions = {('received', 'dispatch'): 'in_transit', ('in_transit', 'receive'): 'sorting', ('sorting', 'finish'): 'processed'}
    measuring = data.action == 'measure' and donation.status in {'sorting', 'processed'}
    if measuring or (data.action == 'finish' and donation.status == 'sorting'):
        for field in ('inbound_kg', 'item_count'):
            if field in data.model_fields_set:
                setattr(donation, field, getattr(data, field))
        if 'route_weights_kg' in data.model_fields_set:
            weights = donation.route_weights_kg or {}
            legacy_weights = {'Dispose': weights['Dispose']} if 'Dispose' in weights else {}
            donation.route_weights_kg = {**legacy_weights, **data.route_weights_kg}
    if measuring:
        record(db, key, 'Warehouse measurements updated', staff.name)
        commit(db)
        return donation_record(donation, db.get(DonationPrivate, key))
    target = transitions.get((donation.status, data.action))
    if not target:
        raise HTTPException(409, 'This action is not available at the current stage.')
    if target == 'processed':
        if not (donation.item_count or donation.inbound_kg or donation.route_weights_kg) and not db.scalar(
            select(Item).where(Item.donation_id == key, Item.archived.is_(False))
        ):
            raise HTTPException(422, 'Add an item or record a count or weight before finishing the donation.')
    donation.status = target
    donation.location = data.location.strip() or ('Warehouse' if target in ['sorting', 'processed'] else 'To warehouse')
    record(db, key, f'{target.replace("_", " ").capitalize()} · {donation.location}' + (f' · {data.notes}' if data.notes else ''), staff.name)
    commit(db)
    return donation_record(donation, db.get(DonationPrivate, key))

@app.post('/api/items', status_code=201)
def create_item(data: ItemInput, request: Request, staff=Depends(staff_user), db: Session = Depends(get_db)):
    donation = require(db, Donation, data.donation_id)
    if donation.status != 'sorting':
        raise HTTPException(409, 'Receive this bag at the warehouse before sorting items.')
    if data.reserved_label:
        if data.category not in {'Re-sale', 'Clean', 'Mend'}:
            raise HTTPException(422, 'Use preprinted labels for resale, wash or mend items.')
        key = scan_key(data.reserved_label)
        label = db.scalar(select(ReservedProductLabel).where(
            (ReservedProductLabel.id == key) | (ReservedProductLabel.reference == key.upper())
        ).with_for_update())
        if not label or db.get(Item, label.id):
            raise HTTPException(409, 'Use an unassigned preprinted product label.')
        item = Item(id=label.id, reference=label.reference, donation_id=donation.id, label_svg=label.svg)
    else:
        item = Item(id=uid(), donation_id=donation.id)
        if data.category in {'Re-sale', 'Clean', 'Mend'}:
            item.label_svg = qr_svg(label_url(request, item.id))
    apply_item(db, item, data, staff)
    # Updating the bag version prevents simultaneous finish/add operations losing items.
    donation.version += 1
    db.add(item)
    db.flush()
    bind_photos(db, item)
    message = (
        f'Recycling batch recorded · {data.piece_count} items · {data.weight_kg:g} kg'
        if data.piece_count is not None else f'Sorted into {item.category} · {item.location}'
    )
    record(db, item.id, message, staff.name)
    commit(db)
    return obj(item, staff)

@app.patch('/api/items/{key}')
def edit_inventory_item(key: str, data: InventoryEdit, staff=Depends(staff_user), db: Session = Depends(get_db)):
    item = require_active_item(db, key)
    check_version(item, data.version)
    title, location = data.title.strip(), data.location.strip()
    details = dict(item.details)
    if item.category == 'Re-sale' and item.status == 'available' and 'asking_price_minor' in data.model_fields_set:
        details['asking_price_minor'] = data.asking_price_minor
    for field in ('notes', 'brand', 'author'):
        value = getattr(data, field)
        if value is not None:
            details[field] = value.strip()
    if not title or not location:
        raise HTTPException(422, 'Enter the item name and location.')
    if item.item_type == 'luxury' and not details.get('notes'):
        raise HTTPException(422, 'Describe the luxury or high-value item in the notes.')
    if item.category == 'Re-sale' and item.item_type == 'clothing' and not details.get('brand'):
        raise HTTPException(422, 'Enter the clothing brand.')
    if item.category == 'Re-sale' and item.item_type == 'book' and not details.get('author'):
        raise HTTPException(422, 'Enter the book author.')
    item.title, item.location = title, location
    item.details = details
    item.version += 1
    record(db, item.id, 'Inventory details updated', staff.name)
    commit(db)
    return obj(item, staff)


@app.delete('/api/items/{key}')
def delete_inventory_item(key: str, data: InventoryDelete, staff=Depends(admin_user), db: Session = Depends(get_db)):
    item = require_active_item(db, key)
    check_version(item, data.version)
    item.archived = True
    item.listed_online = False
    bag = require(db, Donation, item.donation_id)
    bag.version += 1
    record(db, item.id, 'Item deleted from inventory', staff.name)
    commit(db)
    return obj(item, staff)


@app.put('/api/items/{key}/classify')
def classify(key: str, data: ItemInput, version: int, staff=Depends(staff_user), db: Session = Depends(get_db)):
    item = require_active_item(db, key)
    check_version(item, version)
    if item.status != 'awaiting_sort' or item.donation_id != data.donation_id:
        raise HTTPException(409, 'Only returned service items can be reclassified.')
    old = item.category
    apply_item(db, item, data, staff)
    bind_photos(db, item)
    record(db, key, f'Reclassified from {old} to {item.category} · {item.location}', staff.name)
    commit(db)
    return obj(item, staff)

@app.post('/api/items/{key}/action')
def item_action(key: str, data: ActionInput, staff=Depends(staff_user), db: Session = Depends(get_db)):
    item = require_active_item(db, key)
    check_version(item, data.version)
    if data.action == 'move' and item.status not in ['sold', 'donated', 'disposed']:
        if not data.location.strip():
            raise HTTPException(422, 'Enter the new storage location.')
        message = f'Moved to {data.location.strip()}'
        item.location = data.location.strip()
    elif data.action == 'toggle_online' and item.status == 'available':
        if item.item_type not in RESALE_TYPES:
            raise HTTPException(422, 'This item type is not permitted for resale.')
        if data.location:
            if data.location not in get_args(DropoffLocation):
                raise HTTPException(422, 'Choose an approved stock location.')
            item.location = data.location
        item.listed_online = not item.listed_online
        message = 'Marked as listed online' if item.listed_online else 'Marked as not listed online'
    else:
        target = {('awaiting_service', 'send'): 'in_service', ('in_service', 'return'): 'awaiting_sort', ('awaiting_donation', 'donate'): 'donated', ('awaiting_disposal', 'dispose'): 'disposed'}.get((item.status, data.action))
        if not target:
            raise HTTPException(409, 'This action is not available at the current stage.')
        item.status = target
        if target in ['in_service', 'donated']:
            item.location = item.details.get('destination', '')
        elif target == 'disposed':
            item.location = item.details.get('disposal_method', '')
        else:
            item.location = data.location.strip() or 'Warehouse returns'
        message = f'{target.replace("_", " ").capitalize()} · {item.location}'
    record(db, key, message + (f' · {data.notes}' if data.notes else ''), staff.name)
    commit(db)
    return obj(item, staff)

@app.post('/api/items/{key}/sale', status_code=201)
def sell(key: str, data: SaleInput, background_tasks: BackgroundTasks, staff=Depends(staff_user), db: Session = Depends(get_db)):
    if shopify_pos_only():
        raise HTTPException(409, 'Record sales through Shopify POS.')
    item = require_active_item(db, key)
    check_version(item, data.version)
    if item.category != 'Re-sale' or item.status != 'available':
        raise HTTPException(409, 'Only available resale items can be sold.')
    if item.item_type not in RESALE_TYPES:
        raise HTTPException(422, 'This item type is not permitted for resale. Re-sort it first.')
    customer = require(db, Customer, data.customer_id) if data.customer_id else None
    if customer:
        if customer.archived:
            raise HTTPException(422, 'Choose an active customer.')
    sale = Sale(item_id=key, customer_id=data.customer_id, amount_minor=data.amount_minor,
                currency=data.currency, cause_id=item.cause_id or configured_cause_id(db) or default_cause_id(db),
                location=data.location)
    db.add(sale)
    item.status, item.listed_online = 'sold', False
    record(db, key, f'Sold for {data.currency} {data.amount_minor / 100:.2f}', staff.name)
    commit(db)
    if customer and customer.email:
        background_tasks.add_task(thank_you.send, customer.email, 'purchase')
    return obj(sale, staff)

@app.post('/api/donors', status_code=201)
@app.put('/api/donors/{key}')
def save_donor(data: DonorInput, staff=Depends(admin_user), db: Session = Depends(get_db), key: str | None = None):
    for cause_id in data.cause_ids:
        require(db, Cause, cause_id)
    row = require(db, Donor, key) if key else Donor()
    for field, value in data.model_dump().items():
        setattr(row, field, value)
    row.name, row.email, row.phone = data.name.strip(), str(data.email or ''), data.phone.strip()
    db.add(row)
    commit(db)
    return obj(row)


@app.post('/api/customers', status_code=201)
@app.put('/api/customers/{key}')
def save_customer(data: CustomerInput, staff=Depends(admin_user), db: Session = Depends(get_db), key: str | None = None):
    if not data.name.strip():
        raise HTTPException(422, 'Enter the customer name.')
    row = require(db, Customer, key) if key else Customer()
    row.contact_preference = data.contact_preference
    row.name, row.email, row.phone = data.name.strip(), str(data.email or ''), data.phone.strip()
    db.add(row)
    commit(db)
    return obj(row)


@app.post('/api/causes', status_code=201)
@app.put('/api/causes/{key}')
def save_cause(data: CauseInput, staff=Depends(admin_user), db: Session = Depends(get_db), key: str | None = None):
    if not data.name.strip():
        raise HTTPException(422, 'Enter the cause name.')
    row = require(db, Cause, key) if key else Cause()
    row.name, row.description = data.name.strip(), data.description.strip()
    db.add(row)
    commit(db)
    return obj(row)


@app.delete('/api/{collection}/{key}')
def archive_directory_record(collection: Literal['donors', 'customers', 'causes'], key: str,
                             staff=Depends(admin_user), db: Session = Depends(get_db)):
    model = {'donors': Donor, 'customers': Customer, 'causes': Cause}[collection]
    row = require(db, model, key)
    row.archived = True
    commit(db)
    return obj(row)


@app.post('/api/uploads', status_code=201)
async def upload(file: UploadFile, donation_id: str = Form(...), staff=Depends(staff_user), db: Session = Depends(get_db)):
    donation = require(db, Donation, donation_id)
    if donation.status not in ['sorting', 'processed']:
        raise HTTPException(409, 'Receive this bag at the warehouse before taking item photos.')
    raw = await file.read(8 * 1024 * 1024 + 1)
    if len(raw) > 8 * 1024 * 1024:
        raise HTTPException(413, 'Each photo must be under 8 MB.')
    try:
        with Image.open(io.BytesIO(raw)) as image:
            if image.format not in ['JPEG', 'PNG', 'WEBP'] or image.width * image.height > 25000000:
                raise ValueError()
            from PIL import ImageOps
            image = ImageOps.exif_transpose(image).convert('RGB')
            image.thumbnail((1600, 1600))
            image.info.clear()
            name = f'{uuid.uuid4().hex}.jpg'
            output = io.BytesIO()
            image.save(output, 'JPEG', quality=85)
    except (UnidentifiedImageError, ValueError, OSError, Image.DecompressionBombError):
        raise HTTPException(422, 'Choose a JPEG, PNG or WebP photo, at most 25 megapixels.')
    db.add(ItemPhoto(filename=name, donation_id=donation.id, content=output.getvalue()))
    db.commit()
    return {'filename': name, 'donation_id': donation.id, 'donor_id': donation.donor_id}

class PhotoSuggestionInput(BaseModel):
    donation_id: str
    photos: list[str] = Field(min_length=1, max_length=3)
    product_only_confirmed: Literal[True]


photo_ai_slots = BoundedSemaphore(2)
retail_lookup_slots = BoundedSemaphore(2)


class RetailLookupInput(BaseModel):
    query: str = Field(min_length=2, max_length=160, pattern=r'\S')


@app.post('/api/retail-lookup')
def lookup_retail(data: RetailLookupInput, staff=Depends(staff_user)):
    query = ' '.join(data.query.split())
    if len(query) < 2:
        raise HTTPException(422, 'Enter a product name or model.')
    if not retail_lookup.enabled():
        raise HTTPException(503, 'Retail lookup is not configured.')
    if not retail_lookup_slots.acquire(blocking=False):
        raise HTTPException(429, 'Retail lookup is busy. Try again shortly.')
    try:
        return {'matches': retail_lookup.search(query)}
    except (httpx.HTTPError, OSError, ValueError):
        raise HTTPException(502, 'Retail lookup is unavailable. Try again or enter a verified price.') from None
    finally:
        retail_lookup_slots.release()


@app.post('/api/photo-suggestions')
def photo_suggestion(data: PhotoSuggestionInput, staff=Depends(staff_user), db: Session = Depends(get_db)):
    config = photo_ai.settings() if pii_engine is not None else None
    if not config:
        raise HTTPException(503, 'Photo AI is not configured.')
    donation = require(db, Donation, data.donation_id)
    if donation.status not in {'sorting', 'processed'} or len(set(data.photos)) != len(data.photos):
        raise HTTPException(422, 'Select different product photos from the bag being sorted.')
    images = []
    for filename in data.photos:
        photo = db.get(ItemPhoto, filename)
        if not photo or photo.donation_id != donation.id:
            raise HTTPException(422, 'Use photos uploaded for this donation.')
        images.append(photo.content)
    db.rollback()
    if not photo_ai_slots.acquire(blocking=False):
        raise HTTPException(429, 'Photo AI is busy. Try again shortly.')
    try:
        suggestion = photo_ai.suggest(config, images)
        if not suggestion['retail_aed_fils'] and suggestion['brand'] and suggestion['item_type']:
            prior = db.scalars(select(Item.details).where(
                Item.category == 'Re-sale', Item.item_type == suggestion['item_type'], Item.archived.is_(False),
            ).order_by(Item.created_at.desc()).limit(200))
            brand = suggestion['brand'].strip().casefold()
            amounts = [details['original_retail_fils'] for details in prior
                       if details.get('original_retail_fils') and (details.get('brand') or '').strip().casefold() == brand]
            if amounts:
                suggestion['retail_aed_fils'] = round(sum(amounts) / len(amounts))
                suggestion['retail_price_basis'] = 'average'
        return suggestion
    except (httpx.HTTPError, OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise HTTPException(502, 'Photo AI could not return a suggestion. Continue sorting or try again.') from None
    finally:
        photo_ai_slots.release()


class ChatGPTSuggestionInput(BaseModel):
    result: str = Field(min_length=1, max_length=8000)


@app.post('/api/photo-suggestions/import')
def import_photo_suggestion(data: ChatGPTSuggestionInput, staff=Depends(staff_user)):
    if pii_engine is None:
        raise HTTPException(503, 'Separate contact storage is required.')
    payload = data.result.strip()
    if payload.startswith('```') and payload.endswith('```') and '\n' in payload:
        payload = payload.split('\n', 1)[1][:-3].strip()
    try:
        suggestion = photo_ai.PhotoSuggestion.model_validate_json(payload)
    except ValueError:
        raise HTTPException(422, 'Copy the complete JSON reply from ChatGPT and try again.') from None
    return photo_ai.normalize_suggestion(suggestion, allow_retail_lookup=True)


@app.get('/api/photos/{name}')
def photo(name: str, staff=Depends(staff_user), db: Session = Depends(get_db)):
    saved = db.get(ItemPhoto, name)
    if saved:
        return Response(content=saved.content, media_type=saved.media_type)
    if Path(name).name != name or name.startswith('.') or not (UPLOADS / name).is_file():
        raise HTTPException(404, 'Photo not found.')
    return FileResponse(UPLOADS / name)

@app.get('/api/resolve')
def resolve(code: str, staff=Depends(staff_user), db: Session = Depends(get_db)):
    code = scan_key(code)
    for model, kind in [(Donation, 'donation'), (Item, 'item')]:
        row = db.scalar(select(model).where((model.id == code) | (model.reference == code.upper())))
        if row and (model is Donation or not row.archived):
            return {'kind': kind, 'id': row.id}
    raise HTTPException(404, 'No matching bag or item. Check the reference and try again.')

def qr_svg(url):
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=4)
    qr.add_data(url)
    qr.make(fit=True)
    return qr.make_image(image_factory=qrcode.image.svg.SvgPathImage).to_string().decode()

def scan_key(code):
    return code.strip().rstrip('/').split('/')[-1].split('?')[0]

def label_url(request: Request, key: str) -> str:
    base = (os.getenv('PUBLIC_BASE_URL') or str(request.base_url)).rstrip('/')
    return f'{base}/track/{key}'

class LabelBatchInput(BaseModel):
    count: int = Field(ge=1, le=100)

@app.post('/api/product-labels', status_code=201)
def reserve_product_labels(data: LabelBatchInput, request: Request, staff=Depends(staff_user), db: Session = Depends(get_db)):
    ids = [uid() for _ in range(data.count)]
    db.add_all(ReservedProductLabel(id=key, svg=qr_svg(label_url(request, key))) for key in ids)
    commit(db)
    return {'ids': ids}

@app.get('/api/labels', response_class=HTMLResponse)
def labels(ids: str, request: Request, paper: Literal['credit-card', 'index-card'] = 'credit-card',
           staff=Depends(staff_user), db: Session = Depends(get_db)):
    keys = ids.split(',')
    if len(keys) > 100:
        raise HTTPException(422, 'Print up to 100 labels at once.')
    cards = []
    for key in keys:
        row = db.get(Donation, key) or db.get(Item, key) or db.get(ReservedProductLabel, key)
        if not row or (isinstance(row, Item) and row.archived):
            raise HTTPException(404, 'Label record not found.')
        is_bag = isinstance(row, Donation)
        title = 'Donation bag' if is_bag else row.title if isinstance(row, Item) else 'Product label'
        svg = row.svg if isinstance(row, ReservedProductLabel) else (
            (None if is_bag else row.label_svg) or qr_svg(label_url(request, row.id))
        )
        kind = 'bag-label' if is_bag else 'item-label'
        artwork = f'<div class="qr-artwork">{svg}</div>'
        cards.append(f'<article class="{kind}">{artwork}<div><img class="print-brand" '
                     f'src="/brand/thrift-for-good-logo.png" alt="THRIFT FOR GOOD"/>'
                     f'<p>{escape(title)}</p><strong>{escape(row.reference)}</strong></div></article>')
    page_size = '5in 3in' if paper == 'index-card' else '85.6mm 53.98mm'
    body_classes = ' '.join(filter(None, ('single-label' if len(cards) == 1 else '', paper)))
    return """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Thrift for Good QR labels</title><link rel="stylesheet" href="/brand/theme.css">
<style>
body{margin:0;padding:16px;text-align:center;background:white}
main{display:flex;flex-wrap:wrap;align-items:center;justify-content:center;gap:16px}
article{box-sizing:border-box;display:flex;align-items:center;break-inside:avoid;text-align:left}
article>div{min-width:0;overflow-wrap:anywhere}
article p{margin:4px 0}
svg{display:block;flex-shrink:0;width:36mm;height:36mm}
.print-brand{display:block;width:100%;max-width:34mm;height:auto}
.item-label{width:76mm;max-width:100%;min-height:38mm;border:1px dashed #aaa;padding:1mm;font-size:13px}
.bag-label{flex:0 0 100%;flex-direction:column;text-align:center}
.qr-artwork{display:grid;place-items:center;flex:none}
.bag-label svg{width:min(108mm,100%);height:auto;aspect-ratio:1}
.bag-label .print-brand{margin:auto}
button{font:inherit;font-size:.75em;padding:9px;max-width:100%;margin:0 0 12px;cursor:pointer;background:var(--brand-orange,#f19820);border:0;border-radius:7px}
#native:target~button{display:none}
@media screen{
    .bag-label .qr-artwork{width:100%}
    .single-label{box-sizing:border-box;height:100dvh;display:flex;flex-direction:column;padding:8px 12px}
    .single-label button{align-self:center;flex:none;margin:0 0 4px}
    .single-label main{display:block;flex:1;min-height:0}
    .single-label article{display:grid;width:100%;height:100%;min-height:0;padding:0;border:0;text-align:center;font:inherit;grid-template-rows:minmax(0,1fr) auto;justify-items:center}
    .single-label .print-brand{margin:auto}
    .single-label .qr-artwork{width:100%;height:100%;min-height:0;container-type:size}
    .single-label .qr-artwork svg{height:auto;aspect-ratio:1;width:min(108mm,100%,max(1px,calc(100dvh - 145px)))}
    @supports (width: 1cqh){
        .single-label .qr-artwork svg{width:min(108mm,100cqw,100cqh)}
    }
}
@page{size:""" + page_size + """;margin:0}
@media print{
    button{display:none}
    body{padding:0}
    main{display:block}
    .bag-label,.item-label{
        width:100%;max-width:85.6mm;height:52mm;min-height:0;margin:0 auto;
        padding:3mm;border:0;flex-direction:row;justify-content:center;gap:2mm;
        text-align:left;font-size:9pt;line-height:1.2
    }
    article:not(:last-child){break-after:page;page-break-after:always}
    article .qr-artwork,article .qr-artwork svg{width:40mm;height:40mm}
    article>div:last-child{flex:1;max-width:37.6mm}
    article p{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:6;overflow:hidden}
    article .print-brand{margin:0;max-width:32mm}
    .index-card article{max-width:5in;height:74mm;gap:4mm}
    .index-card article .qr-artwork,.index-card article .qr-artwork svg{width:48mm;height:48mm}
    .index-card article>div:last-child{max-width:58mm}
}
</style></head>""" + f'<body class="{body_classes}">' + (
         '<span id="native" hidden></span>'
         '<button onclick="window.print()">Print labels / Save PDF</button><main>'
         + ''.join(cards) + '</main></body></html>')

@app.get('/api/items/{key}/shopify-export')
def shopify_export(key: str, staff=Depends(staff_user), db: Session = Depends(get_db)):
    item = require_active_item(db, key)
    if item.category != 'Re-sale' or item.status != 'available':
        raise HTTPException(409, 'Only available resale items can be exported.')
    if item.item_type not in RESALE_TYPES:
        raise HTTPException(422, 'This item type is not permitted for resale.')
    # An offline draft, deliberately excluding donor/customer information.
    return {'mode': 'draft_only', 'currency': 'AED', 'sku': item.reference, 'title': item.title, 'description': item.details.get('description', ''), 'vendor': item.details.get('brand', ''), 'product_type': item.item_type, 'condition': item.details.get('condition'), 'materials': item.details.get('materials', []), **({'cause': require(db, Cause, item.cause_id).name if item.cause_id else None} if staff.role == 'admin' else {}), 'quantity': 1, 'asking_price_minor': item.details.get('asking_price_minor'), 'photo_files': item.details.get('photos', []), 'note': 'Map this draft to Shopify GraphQL; configure credentials, price, media upload and order webhooks before live sync.'}

@app.get('/android/download')
def download_android():
    apk = ROOT.parent / 'artifacts' / 'GivingFlow-debug.apk'
    if not apk.is_file():
        raise HTTPException(404, 'Android APK not built yet. See docs/ANDROID.md.')
    return FileResponse(apk, media_type='application/vnd.android.package-archive', filename='ThriftForGood-test.apk')

@app.get('/android', response_class=HTMLResponse)
def android_setup(request: Request):
    base = os.getenv('PUBLIC_BASE_URL', str(request.base_url).rstrip('/'))
    download = base + '/android/download'
    return '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Thrift for Good Android test</title><link rel="stylesheet" href="/brand/theme.css"><style>body{font-size:16px;background:var(--brand-surface);color:var(--brand-ink);margin:0;padding:24px}main{max-width:560px;margin:20px auto;background:white;border:1px solid var(--brand-grey);border-radius:12px;padding:26px}h1{font-size:27px}p,li{line-height:1.7}code{background:var(--brand-tint);padding:5px;overflow-wrap:anywhere}a{display:block;background:var(--brand-orange);color:var(--brand-ink);padding:15px;border-radius:7px;text-decoration:none;text-align:center}svg{width:180px;height:180px;display:block;margin:10px auto}small{color:var(--brand-muted)}</style></head><body><main><img src="/brand/thrift-for-good-logo.png" alt="THRIFT FOR GOOD" style="display:block;width:100%;max-width:300px;height:auto;margin:10px 0 25px"/><h1>Thrift for Good for Android</h1><p>Install the test app on your Android 8 or newer phone or tablet. Connect the phone to the same Wi-Fi network as your PC.</p><a href="/android/download">Download Android test APK</a>' + qr_svg(download) + '<p>Scan this QR on your phone to download the installer.</p><ol><li>Download and open the APK. If Android asks, allow your browser to install this test app. Keep Play Protect enabled.</li><li>Open <b>THRIFT FOR GOOD</b>.</li><li>Use server address <code>' + escape(base) + '</code> and tap <b>Test connection &amp; open workspace</b>.</li><li>Sign in with the same staff account as on your PC.</li><li>Receive a donation, print its bag label, dispatch and scan it at the warehouse, then sort and photograph its items.</li></ol><p>Native camera capture, QR scanning and Android printing work over this local HTTP connection. Records and photos are stored in PostgreSQL on your PC.</p><small>Debug-signed prototype for a trusted local network. Keep the PC awake and Docker running. It needs a connection to the PC and does not store an offline copy of the database.</small></main></body></html>'

DIST = ROOT.parent / 'frontend' / 'dist'
if DIST.is_dir():
    app.mount('/assets', StaticFiles(directory=DIST / 'assets'), name='assets')
    if (DIST / 'brand').is_dir():
        app.mount('/brand', StaticFiles(directory=DIST / 'brand'), name='brand')

@app.get('/{path:path}')
def spa(path: str):
    if path.startswith('api/'):
        raise HTTPException(404, 'API endpoint not found.')
    if DIST.is_dir():
        return FileResponse(DIST / 'index.html', headers={'Cache-Control': 'no-cache'})
    return HTMLResponse('<h1>Thrift for Good API is running</h1><p>Start the React frontend on port 5173, or build frontend/dist.</p>')
