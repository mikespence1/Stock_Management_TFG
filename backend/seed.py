"""Idempotent fictional demonstration records; never contacts external services."""
import os
import re
from datetime import timedelta
from sqlalchemy import select

DEMO_DROPOFFS = ('Sustainability Hub', 'Times Square', 'DIP', 'The Palm')
DEMO_BAG_EVENT = 'Donation received · Demo record'
DEMO_SALE_EVENT = 'Sold · Demo transaction'
DEMO_SALES = {
    'Lightweight jacket': ('customer3@example.com', 3500),
    'Linen blend shirt': ('customer4@example.com', 2400),
    'Pride and Prejudice': ('customer5@example.com', 900),
    'Treasure Island': ('customer6@example.com', 750),
}


def assign_demo_locations_and_sales(db):
    from .app import Customer, Donation, DonationPrivate, Event, Item, Sale, now

    seeded_bag_ids = select(Event.entity_id).where(Event.message == DEMO_BAG_EVENT)
    bags = db.scalars(select(Donation).where(Donation.id.in_(seeded_bag_ids))
                      .order_by(Donation.created_at, Donation.reference)).all()
    private_bag_ids = set(db.scalars(select(DonationPrivate.donation_id).where(
        DonationPrivate.donation_id.in_([bag.id for bag in bags]),
        DonationPrivate.notes.startswith('Fictional demo donation'),
    )))
    bags = [bag for bag in bags if bag.id in private_bag_ids]
    if not bags:
        return
    for index, bag in enumerate(bags):
        if not bag.dropoff_location:
            bag.dropoff_location = DEMO_DROPOFFS[index % len(DEMO_DROPOFFS)]
        if bag.status == 'received' and bag.location == 'Shop reception':
            bag.location = bag.dropoff_location

    sites = {bag.id: bag.dropoff_location for bag in bags}
    demo_items = [item for item in db.scalars(select(Item).where(Item.donation_id.in_(sites)))
                  if item.details.get('notes', '').startswith('Fictional demo item')]
    items_by_id = {item.id: item for item in demo_items}
    sales = {sale.item_id: sale for sale in db.scalars(select(Sale).where(Sale.item_id.in_(items_by_id)))}
    seeded_sale_ids = set(db.scalars(select(Event.entity_id).where(
        Event.message == DEMO_SALE_EVENT, Event.entity_id.in_(sales),
    )))
    updated_location_ids = set(db.scalars(select(Event.entity_id).where(
        Event.entity_id.in_(items_by_id),
        Event.message.startswith('Moved to ') | (Event.message == 'Inventory details updated'),
    )))
    for item in demo_items:
        site = sites[item.donation_id]
        if not item.archived and item.id not in updated_location_ids and re.fullmatch(r'A-\d{2} / Shelf \d{2}', item.location):
            item.location = site
        existing_sale = sales.get(item.id)
        if existing_sale and item.id in seeded_sale_ids and not existing_sale.location:
            existing_sale.location = site

    customers = {customer.email: customer for customer in db.scalars(select(Customer).where(
        Customer.email.in_([email for email, _ in DEMO_SALES.values()]), Customer.archived.is_(False),
    ))}
    candidates = [item for item in demo_items if item.title in DEMO_SALES and not item.archived
                  and item.category == 'Re-sale' and item.status == 'available' and item.id not in sales]
    manual_item_ids = set(db.scalars(select(Event.entity_id).where(
        Event.entity_id.in_([item.id for item in candidates]),
        ~Event.message.startswith('Sorted into Re-sale'),
    )))
    for item in candidates:
        email, amount = DEMO_SALES[item.title]
        customer = customers.get(email)
        if not customer or item.id in manual_item_ids:
            continue
        sold_at = now()
        item.status, item.listed_online = 'sold', False
        db.add(Sale(item_id=item.id, customer_id=customer.id, amount_minor=amount, currency='AED',
                    cause_id=item.cause_id, location=sites[item.donation_id], created_at=sold_at))
        db.add(Event(entity_id=item.id, message=DEMO_SALE_EVENT, actor='Jen Sault', created_at=sold_at))

def seed(db):
    from .app import Cause, Customer, Donation, DonationPrivate, Donor, Event, Item, Sale, Staff, UPLOADS, now, password_hash
    email = os.getenv('STAFF_EMAIL', 'staff@givingflow.local').lower()
    staff = db.scalar(select(Staff).where(Staff.email == email))
    if not staff and not db.scalar(select(Staff)):
        db.add(Staff(email=email, name='Jen Sault', title='Founder and MD',
                     password=password_hash(os.getenv('STAFF_PASSWORD') or 'GivingFlow123!')))
        db.commit()
    elif staff and staff.name == 'Alex Morgan':
        staff.name, staff.title = 'Jen Sault', 'Founder and MD'
        db.commit()
    if db.scalar(select(Donation)):
        # Correct only untouched fictional examples from earlier demo releases.
        # Keep their IDs, QR labels, bag links and history intact.
        replacements = {
            ('toy', 'Wooden toy'): ('scarf', 'Cotton scarf'),
            ('homeware', 'Ceramic vase'): ('scarf', 'Cotton scarf'),
            ('homeware', 'Ceramic bowl'): ('belt', 'Leather belt'),
            ('bag', 'Canvas bag'): ('luxury', 'Designer shoulder bag'),
        }
        for item in db.scalars(select(Item)):
            if item.details.get('notes') != 'Fictional demo item':
                continue
            replacement = replacements.get((item.item_type, item.title))
            if item.category == 'Dispose' and item.item_type != 'textiles':
                item.item_type, item.title = 'textiles', 'Worn cotton textiles'
                item.details = {**item.details, 'disposal_method': 'Textile recycling',
                                'notes': 'Fictional demo item ? bagged separately and marked for recycling'}
            elif replacement:
                item.item_type, item.title = replacement
                if item.item_type == 'luxury':
                    item.details = {**item.details, 'notes': 'Fictional demo item ? designer bag, flag for valuation'}
            if item.item_type in ('book', 'clothing') and item.details.get('condition') == 'fair':
                item.details = {**item.details, 'condition': 'good'}
        assign_demo_locations_and_sales(db)
        db.commit()
        return
    causes = [Cause(name=n, description=d) for n, d in [('Community Food Fund', 'Meals and essentials for local families'), ('Bright Futures', 'School supplies and youth opportunities'), ('Safe Haven', 'Practical help for people without a home'), ('Care Together', 'Support for older people'), ('Green Tomorrow', 'Repair, reuse and environmental projects')]]
    db.add_all(causes)
    db.flush()
    names = ['Amira Hassan', 'James Wilson', 'Priya Shah', 'Omar Khalid', 'Sophie Martin', 'Daniel Okafor', 'Leila Ahmed', 'Maya Chen', 'Noah Taylor', 'Fatima Ali']
    donors = [Donor(name=name, email=f'donor{i+1}@example.com', phone=f'+44 7700 900{i:03}', nationality=['British', 'Emirati', 'Indian', 'Canadian', 'French'][i % 5], contact_preference=['none', 'email', 'phone'][i % 3], cause_ids=[causes[i % 5].id]) for i, name in enumerate(names)]
    customers = [Customer(name=name, email=f'customer{i+1}@example.com', phone=f'+44 7700 901{i:03}') for i, name in enumerate(['Emma Parker', 'Yusuf Malik', 'Chloe Evans', 'Arjun Patel', 'Grace Kim', 'Adam Green'])]
    db.add_all(donors + customers)
    db.flush()
    bags = []
    for i in range(15):
        status = 'received' if i < 3 else 'in_transit' if i < 5 else 'sorting' if i < 8 else 'processed'
        dropoff = DEMO_DROPOFFS[i % len(DEMO_DROPOFFS)]
        donation_type = 'Recyclable Textiles' if i == 14 else 'Clothing' if i % 2 == 0 else 'Books'
        bag = Donation(dropoff_location=dropoff, donation_type=donation_type, donor_id=None if i in [2, 9] else donors[i % 10].id, anonymous=i in [2, 9], status=status, location=dropoff if i < 3 else 'Warehouse A', created_at=now() - timedelta(days=15-i))
        db.add(bag)
        db.flush()
        db.add(DonationPrivate(donation_id=bag.id, notes='Fictional demo donation - marked for textile recycling' if i == 14 else 'Fictional demo donation'))
        bags.append(bag)
        db.add(Event(entity_id=bag.id, message=DEMO_BAG_EVENT, actor='Jen Sault', created_at=bag.created_at))
        if status != 'received':
            db.add(Event(entity_id=bag.id, message='Dispatched to warehouse', actor='Jen Sault', created_at=bag.created_at + timedelta(hours=1)))
        if status in ['sorting', 'processed']:
            db.add(Event(entity_id=bag.id, message='Received at warehouse · Sorting started', actor='Sam Rivera', created_at=bag.created_at + timedelta(hours=3)))
    colors = ['#7b8e73', '#ab765e', '#607d8b', '#bcad8d', '#706b8d']
    for n, color in enumerate(colors):
        for view in range(3):
            name = f'demo-clothing-{n}-{view}.svg'
            # Local, clearly identified illustration placeholders, not real item photographs.
            artwork = f'<svg xmlns="http://www.w3.org/2000/svg" width="500" height="500" viewBox="0 0 500 500"><rect width="500" height="500" fill="#f0eee8"/><path d="M170 100L100 150L130 230L170 210L170 400L330 400L330 210L370 230L400 150L330 100L290 120Q250 160 210 120Z" fill="{color}"/><path d="M210 120Q250 190 290 120" fill="none" stroke="#fff" stroke-opacity=".5" stroke-width="5"/><text x="250" y="465" font-family="sans-serif" text-anchor="middle" font-size="16" fill="#5f665e">DEMO ILLUSTRATION · VIEW {view+1}</text></svg>'
            (UPLOADS / name).write_text(artwork, encoding='utf-8')
    clothing = ['Linen blend shirt', 'Everyday cotton tee', 'Classic knit jumper', 'Lightweight jacket', 'Relaxed summer dress', 'Denim overshirt', 'Soft wool cardigan', 'Tailored trousers', 'Striped polo shirt', 'Cotton weekend top']
    books = [('The Secret Garden', 'Frances Hodgson Burnett'), ('Pride and Prejudice', 'Jane Austen'), ('A Room of One’s Own', 'Virginia Woolf'), ('The Wind in the Willows', 'Kenneth Grahame'), ('Little Women', 'Louisa May Alcott'), ('The Railway Children', 'E. Nesbit'), ('Treasure Island', 'Robert Louis Stevenson'), ('Emma', 'Jane Austen'), ('Jane Eyre', 'Charlotte Brontë'), ('The Jungle Book', 'Rudyard Kipling')]
    for group, category in enumerate(['Re-sale', 'Re-sale', 'Donate', 'Mend', 'Clean', 'Dispose']):
        for i in range(10):
            item_type = 'clothing' if group == 0 else 'book' if group == 1 else ['clothing', 'belt', 'shoes', 'scarf', 'luxury'][i % 5]
            title = clothing[i] if group == 0 else books[i][0] if group == 1 else f'{["Winter coat", "Leather belt", "Walking shoes", "Cotton scarf", "Designer shoulder bag"][i % 5]}'
            status = {'Re-sale': 'available', 'Donate': 'awaiting_donation', 'Mend': 'awaiting_service', 'Clean': 'awaiting_service', 'Dispose': 'awaiting_disposal'}[category]
            if category in ['Mend', 'Clean'] and i < 3:
                status = 'in_service'
            if category in ['Mend', 'Clean'] and i == 3:
                status = 'awaiting_sort'
            if category == 'Donate' and i < 2:
                status = 'donated'
            if category == 'Dispose' and i < 2:
                status = 'disposed'
            details = {'condition': ['excellent', 'very good', 'good'][i % 3], 'notes': 'Fictional demo item'}
            if group == 0:
                details.update(brand=['M&S', 'Uniqlo', 'Next', 'Zara', 'COS'][i % 5], photos=[f'demo-clothing-{i%5}-{v}.svg' for v in range(3)], materials=[{'name': 'Cotton', 'percent': 55}, {'name': 'Nylon', 'percent': 45}])
            if group == 1:
                details['author'] = books[i][1]
            if category in ['Donate', 'Mend', 'Clean']:
                details['destination'] = {'Donate': 'Safe Haven Community Centre', 'Mend': 'Stitch & Care workshop', 'Clean': 'Fresh Start laundry'}[category]
            if category == 'Dispose':
                item_type, title = 'textiles', 'Worn cotton textiles'
                details.update(disposal_method='Textile recycling',
                               notes='Fictional demo item ? bagged separately and marked for recycling')
            elif item_type == 'luxury':
                details['notes'] = 'Fictional demo item ? designer bag, flag for valuation'
            item = Item(donation_id=bags[14 if category == 'Dispose' else 5 + i % 9].id, category=category, item_type=item_type, title=title, status=status, location=f'A-{group+1:02d} / Shelf {i+1:02d}', cause_id=causes[i % 5].id if category == 'Re-sale' else None, listed_online=category == 'Re-sale' and i % 3 == 0, details=details, created_at=now() - timedelta(days=10-i))
            db.add(item)
            db.flush()
            db.add(Event(entity_id=item.id, message=f'Sorted into {category} · {item.location}', actor='Sam Rivera', created_at=item.created_at))
            if group < 2 and i == 9:
                item.status, item.listed_online = 'sold', False
                db.add(Sale(item_id=item.id, customer_id=customers[group].id, amount_minor=1800 if group == 0 else 450, currency='AED', cause_id=item.cause_id))
                db.add(Event(entity_id=item.id, message=DEMO_SALE_EVENT, actor='Jen Sault'))
            elif status != {'Re-sale': 'available', 'Donate': 'awaiting_donation', 'Mend': 'awaiting_service', 'Clean': 'awaiting_service', 'Dispose': 'awaiting_disposal'}[category]:
                db.add(Event(entity_id=item.id, message=f'Status updated · {status.replace("_", " ")}', actor='Sam Rivera'))
    assign_demo_locations_and_sales(db)
    db.commit()
