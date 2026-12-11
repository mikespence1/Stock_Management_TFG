"""Integration tests use isolated SQLite memory or a disposable PostgreSQL schema."""
import io
import os
import uuid
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend import app as module

@pytest.fixture
def client(monkeypatch):
    url = os.getenv('TEST_DATABASE_URL')
    schema = 'test_' + uuid.uuid4().hex
    if url:
        root_engine = create_engine(url)
        with root_engine.begin() as conn:
            conn.execute(text(f'CREATE SCHEMA {schema}'))
        engine = root_engine.execution_options(schema_translate_map={None: schema})
    else:
        root_engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        engine = root_engine
    monkeypatch.setattr(module, 'engine', engine)
    monkeypatch.setattr(module, 'SessionLocal', sessionmaker(engine, expire_on_commit=False))
    module.login_attempts.clear()
    monkeypatch.setenv('STAFF_EMAIL', 'staff@givingflow.local')
    monkeypatch.setenv('STAFF_PASSWORD', 'GivingFlow123!')
    with TestClient(module.app) as c:
        with module.SessionLocal() as db:
            db.scalar(select(module.Staff).where(module.Staff.email == 'staff@givingflow.local')).role = 'admin'
            db.commit()
        assert c.post('/api/login', json={'email':'staff@givingflow.local','password':'GivingFlow123!'}).status_code == 200
        yield c
    if url:
        with root_engine.begin() as conn:
            conn.execute(text(f'DROP SCHEMA {schema} CASCADE'))
    root_engine.dispose()

def bootstrap(client):
    return client.get('/api/bootstrap').json()


def test_user_permissions_and_admin_password_reset(client):
    account = client.post('/api/staff', json={
        'username': 'shop-user', 'name': 'Shop User', 'password': 'first-password',
    })
    assert account.status_code == 201
    assert account.json()['role'] == 'user'
    assert 'password' not in account.json()
    assert client.get('/api/staff').status_code == 200
    bag = sorting_bag(client)
    item = create_item(client, bag, 'Dispose', item_type='textiles', title='Recycling batch',
                       piece_count=2, weight_kg=1).json()
    with TestClient(module.app) as user:
        assert user.post('/api/login', json={'email': 'shop-user', 'password': 'first-password'}).status_code == 200
        workspace = bootstrap(user)
        assert workspace['staff']['role'] == 'user'
        assert 'phone' not in workspace['donors'][0]
        assert user.post('/api/donations', json={'anonymous': True, 'location': 'DIP'}).status_code == 201
        assert user.delete(f"/api/items/{item['id']}").status_code == 403
        assert user.post('/api/causes', json={'name': 'Blocked'}).status_code == 403
        assert user.put(f"/api/donors/{workspace['donors'][0]['id']}", json={'name': 'Blocked'}).status_code == 403
        assert user.get('/api/staff').status_code == 403
        assert user.put(f"/api/staff/{account.json()['id']}/password", json={'password': 'blocked-password'}).status_code == 403
        assert client.put(f"/api/staff/{account.json()['id']}/password", json={'password': 'second-password'}).status_code == 200
        assert user.get('/api/bootstrap').status_code == 401
        assert user.post('/api/login', json={'email': 'shop-user', 'password': 'first-password'}).status_code == 401
        assert user.post('/api/login', json={'email': 'shop-user', 'password': 'second-password'}).status_code == 200


def test_admin_edits_staff_identity(client):
    account = client.post('/api/staff', json={
        'username': 'original-user', 'name': 'Original name', 'password': 'initial-password',
    }).json()
    path = f"/api/staff/{account['id']}"
    changes = {'username': ' Updated-User ', 'name': ' Updated name '}
    assert client.put(path, json={**changes, 'username': 'STAFF@givingflow.local'}).status_code == 409
    with TestClient(module.app) as user:
        assert user.post('/api/login', json={'email': 'original-user', 'password': 'initial-password'}).status_code == 200
        assert user.put(path, json=changes).status_code == 403
        response = client.put(path, json=changes)
        assert response.status_code == 200
        updated = {**account, 'email': 'updated-user', 'name': 'Updated name'}
        assert response.json() == updated
        assert bootstrap(user)['staff'] == updated
        assert user.post('/api/login', json={'email': 'original-user', 'password': 'initial-password'}).status_code == 401
        assert user.post('/api/login', json={'email': 'updated-user', 'password': 'initial-password'}).status_code == 200


def test_admin_can_delete_user_but_cannot_delete_admin(client):
    admin_id = bootstrap(client)['staff']['id']
    assert client.delete(f'/api/staff/{admin_id}').status_code == 403
    account = client.post('/api/staff', json={
        'username': 'departing-user', 'name': 'Departing user', 'password': 'initial-password',
    }).json()
    path = f"/api/staff/{account['id']}"
    with TestClient(module.app) as user:
        assert user.post('/api/login', json={'email': 'departing-user', 'password': 'initial-password'}).status_code == 200
        assert user.delete(path).status_code == 403
        assert client.delete(path).status_code == 200
        assert user.get('/api/bootstrap').status_code == 401
        assert user.post('/api/login', json={'email': 'departing-user', 'password': 'initial-password'}).status_code == 401
    assert all(row['id'] != account['id'] for row in client.get('/api/staff').json())


def test_gulf_for_good_is_the_default_resale_cause(client):
    cause = client.post('/api/causes', json={'name': 'Gulf for Good'}).json()
    assert bootstrap(client)['default_cause_id'] == cause['id']
    bag = sorting_bag(client)
    fields = {'item_type': 'book', 'title': 'Resale book', 'author': 'Test author',
              'condition': 'good', 'location': 'Shelf 2'}
    result = create_item(client, bag, 'Re-sale', **fields)
    assert result.status_code == 201, result.text
    assert result.json()['cause_id'] == cause['id']

def test_typed_donation_signature_is_saved_with_the_accepted_version(client, monkeypatch):
    monkeypatch.setenv('DONATION_TERMS_TEXT', 'Approved donation terms.')
    monkeypatch.setenv('DONATION_TERMS_VERSION', '2026-11')
    payload = {
        'donor': {'name': 'Test Donor'}, 'accepted_declaration': True,
        'terms_version': '2026-11', 'signature_name': ' Test Donor ',
    }
    assert client.post('/api/donations', json={**payload, 'anonymous': True}).status_code == 422
    assert client.post('/api/donations', json={**payload, 'terms_version': 'old'}).status_code == 422
    result = client.post('/api/donations', json=payload)
    assert result.status_code == 201, result.text
    saved = next(row for row in bootstrap(client)['donations'] if row['id'] == result.json()['id'])
    assert saved['signature_name'] == 'Test Donor'
    assert saved['terms_version'] == '2026-11' and saved['declaration_at']

def test_donation_terms_and_weight_only_completion(client, monkeypatch):
    monkeypatch.setenv('DONATION_TERMS_TEXT', 'Approved donation terms.')
    monkeypatch.setenv('DONATION_TERMS_VERSION', '2026-11')
    payload = {'anonymous': True, 'location': 'DIP', 'package_count': 4}
    assert client.post('/api/donations', json=payload).status_code == 422
    response = client.post('/api/donations', json={
        **payload, 'accepted_declaration': True, 'terms_version': '2026-11',
    })
    assert response.status_code == 201, response.text
    donation = response.json()
    assert donation['package_count'] == 4 and donation['declaration_at']
    for action in ['dispatch', 'receive']:
        response = client.post(f"/api/donations/{donation['id']}/action", json={
            'action': action, 'version': donation['version'],
        })
        assert response.status_code == 200, response.text
        donation = response.json()
    response = client.post(f"/api/donations/{donation['id']}/action", json={
        'action': 'measure', 'version': donation['version'],
        'inbound_kg': 7.5, 'item_count': 8, 'route_weights_kg': {'Recycle': 7.4},
    })
    assert response.status_code == 200, response.text
    assert response.json()['status'] == 'sorting'
    response = client.post(f"/api/donations/{donation['id']}/action", json={
        'action': 'finish', 'version': response.json()['version'],
    })
    assert response.status_code == 200, response.text
    assert response.json()['item_count'] == 8
    assert response.json()['inbound_kg'] == 7.5
    assert response.json()['route_weights_kg'] == {'Recycle': 7.4}


def test_reserved_product_label_can_only_be_claimed_once(client, monkeypatch):
    donation = sorting_bag(client)
    cause_id = bootstrap(client)['causes'][0]['id']
    monkeypatch.setenv('ACTIVE_CAUSE_ID', cause_id)
    label_id = client.post('/api/product-labels', json={'count': 1}).json()['ids'][0]
    assert client.get('/api/labels', params={'ids': label_id}).status_code == 200
    payload = {
        'donation_id': donation['id'], 'category': 'Re-sale', 'item_type': 'shoes',
        'title': 'Test shoes', 'condition': 'excellent', 'location': 'DIP',
        'asking_price_minor': 4000, 'reserved_label': f'https://app.example/track/{label_id}',
    }
    response = client.post('/api/items', json=payload)
    assert response.status_code == 201, response.text
    assert response.json()['id'] == label_id
    assert response.json()['cause_id'] == cause_id
    assert client.get(f'/api/items/{label_id}/shopify-export').json()['asking_price_minor'] == 4000
    assert client.get('/api/resolve', params={'code': label_id}).json() == {'kind': 'item', 'id': label_id}
    assert client.post('/api/items', json=payload).status_code == 409


def test_retail_lookup_returns_sourced_aed_offers_and_saves_verified_rrp(client, monkeypatch, tmp_path):
    key = tmp_path / 'serpapi.key'
    monkeypatch.setenv('RETAIL_LOOKUP_KEY_FILE', str(key))
    assert not bootstrap(client)['retail_lookup_available']
    assert client.post('/api/retail-lookup', json={'query': 'J40 jeans'}).status_code == 503
    key.write_text('test-key', encoding='utf-8')
    assert bootstrap(client)['retail_lookup_available']
    source = 'https://retailer.example/j40'

    def provider(request):
        assert request.url.host == 'serpapi.com'
        assert dict(request.url.params) == {
            'q': 'J40 jeans', 'gl': 'ae', 'hl': 'en', 'engine': 'google_shopping', 'api_key': 'test-key',
        }
        return httpx.Response(200, json={'shopping_results': [
            {'title': 'J40 jeans', 'source': 'Retailer', 'link': source, 'price': 'AED 250',
             'extracted_price': 250, 'old_price': 'AED 350.50', 'extracted_old_price': 350.5},
            {'title': 'J40 jeans', 'link': 'https://retailer.example/us', 'price': '$50', 'extracted_price': 50},
            {'title': 'Used J40 jeans', 'link': 'https://retailer.example/used', 'price': 'AED 80', 'extracted_price': 80},
            {'title': 'J40 jeans', 'link': 'javascript:alert(1)', 'price': 'AED 400', 'extracted_price': 400},
        ]})

    def provider_client(**kwargs):
        return httpx.Client(transport=httpx.MockTransport(provider), **kwargs)

    monkeypatch.setattr(module.retail_lookup, 'httpx', SimpleNamespace(Client=provider_client, Timeout=httpx.Timeout))
    lookup = client.post('/api/retail-lookup', json={'query': '  J40   jeans  '})
    assert lookup.status_code == 200
    assert lookup.json()['matches'] == [
        {'title': 'J40 jeans', 'retailer': 'Retailer', 'url': source, 'amount_fils': 35050, 'previous_price': True},
    ]

    bag = sorting_bag(client)
    item = create_item(client, bag, 'Re-sale', item_type='ornament', title='Test ornament',
                       condition='excellent', location='DIP', cause_id=bootstrap(client)['causes'][0]['id'],
                       asking_price_minor=7010, original_retail_fils=35050,
                       retail_source_url=source, retail_price_basis='exact', resale_rrp_percent=20, luxury=True)
    assert item.status_code == 201, item.text
    saved = next(row for row in bootstrap(client)['items'] if row['id'] == item.json()['id'])['details']
    assert saved['retail_source_url'] == source
    assert saved['original_retail_fils'] == 35050
    assert saved['retail_price_basis'] == 'exact'
    assert saved['resale_rrp_percent'] == 20
    assert saved['luxury'] is True
    assert saved['asking_price_minor'] == 7010


def test_recycling_batch_records_count_and_weight_during_sorting(client):
    bag = sorting_bag(client)
    route = {'item_type': 'textiles', 'title': '9 items for recycling', 'piece_count': 9}
    assert create_item(client, bag, 'Dispose', **route).status_code == 422
    assert create_item(client, bag, 'Dispose', **route, weight_kg=0).status_code == 422
    saved = create_item(client, bag, 'Dispose', **route, weight_kg=2.375)
    assert saved.status_code == 201, saved.text
    item = saved.json()
    assert item['details']['piece_count'] == 9
    assert item['details']['weight_kg'] == 2.375
    assert item['status'] == 'awaiting_disposal'
    assert next(row for row in bootstrap(client)['donations'] if row['id'] == bag['id'])['status'] == 'sorting'


def test_deployment_creates_operator_account_and_reset_revokes_sessions(monkeypatch):
    from backend import manage_staff

    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    sessions = sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(module, 'engine', engine)
    monkeypatch.setattr(module, 'SessionLocal', sessions)
    monkeypatch.setattr(manage_staff, 'SessionLocal', sessions)
    monkeypatch.setenv('SEED_DEMO_DATA', 'false')
    monkeypatch.setenv('STAFF_PERSISTENT_SESSIONS', 'true')
    monkeypatch.setattr(manage_staff.sys.stdin, 'isatty', lambda: True)
    module.login_attempts.clear()
    try:
        with TestClient(module.app) as browser:
            assert browser.get('/api/sign-in-config').json() == {'demo': False}
            assert browser.post('/api/login', json={'email':'staff@givingflow.local','password':'GivingFlow123!'}).status_code == 401
            fields = iter(['operations', 'Operations Staff'])
            monkeypatch.setattr('builtins.input', lambda _: next(fields))
            monkeypatch.setattr(manage_staff, 'getpass', lambda _: 'first-password-only')
            assert manage_staff.manage_account('ensure') == 0
            assert manage_staff.manage_account('ensure') == 0
            login = browser.post('/api/login', json={'email':'operations','password':'first-password-only'})
            assert login.status_code == 200
            assert 'Max-Age=31536000' in login.headers['set-cookie']
            with sessions() as db:
                expiry = db.scalar(select(module.LoginSession.expires_at))
                assert expiry.replace(tzinfo=module.timezone.utc) == module.PERSISTENT_SESSION_EXPIRY
            assert browser.get('/api/bootstrap').json()['items'] == []

            monkeypatch.setattr('builtins.input', lambda _: 'operations')
            monkeypatch.setattr(manage_staff, 'getpass', lambda _: 'replacement-password')
            assert manage_staff.manage_account('reset') == 0
            assert browser.get('/api/bootstrap').status_code == 401
            assert browser.post('/api/login', json={'email':'operations','password':'first-password-only'}).status_code == 401
            assert browser.post('/api/login', json={'email':'operations','password':'replacement-password'}).status_code == 200
    finally:
        engine.dispose()


def test_staff_title_and_session_renewal(client):
    assert bootstrap(client)['staff']['name'] == 'Jen Sault'
    assert bootstrap(client)['staff']['title'] == 'Founder and MD'
    with module.SessionLocal() as db:
        session = db.scalar(select(module.LoginSession))
        session.expires_at = module.now() + module.timedelta(minutes=10)
        db.commit()
    response = client.post('/api/session/refresh')
    assert response.status_code == 200
    assert 'Max-Age=604800' in response.headers['set-cookie']
    with module.SessionLocal() as db:
        session = db.scalar(select(module.LoginSession))
        assert session.expires_at.replace(tzinfo=module.timezone.utc) > module.now() + module.timedelta(days=6)
    assert client.post('/api/logout').status_code == 200
    assert client.post('/api/session/refresh').status_code == 401

def new_bag(client, anonymous=True):
    r = client.post('/api/donations', json={'anonymous':anonymous, 'donor': None if anonymous else {'name':'Test Person','email':'person@example.com','contact_preference':'email'}})
    assert r.status_code == 201, r.text
    return r.json()

def bag_action(client, bag, action):
    r = client.post(f'/api/donations/{bag["id"]}/action', json={'action':action,'version':bag['version']})
    assert r.status_code == 200, r.text
    return r.json()

def sorting_bag(client):
    bag = new_bag(client)
    return bag_action(client, bag_action(client, bag, 'dispatch'), 'receive')

def create_item(client, bag, category='Donate', **extra):
    body = {'donation_id':bag['id'], 'category':category, 'item_type':'clothing', 'destination':'Community centre', 'disposal_method':'Textile recycling', **extra}
    return client.post('/api/items', json=body)

def item_action(client, item, action):
    r = client.post(f'/api/items/{item["id"]}/action', json={'action':action, 'version':item['version']})
    assert r.status_code == 200, r.text
    return r.json()

def test_seed_counts_and_auth(client):
    data = bootstrap(client)
    assert len(data['items']) == 60
    assert len(data['donors']) == 10
    assert len(data['customers']) == 6
    for category in ['Donate', 'Mend', 'Clean', 'Dispose']:
        assert sum(i['category']==category for i in data['items']) == 10
    assert sum(i['item_type']=='book' and i['category']=='Re-sale' for i in data['items']) == 10
    assert sum(i['item_type']=='clothing' and i['category']=='Re-sale' for i in data['items']) == 10
    client.post('/api/logout')
    assert client.get('/api/bootstrap').status_code == 401
    assert client.get('/api/photos/demo-clothing-0-0.svg').status_code == 401
    assert client.post('/api/customers',json={'name':'Blocked'}).status_code == 401

def test_anonymity_and_contact_validation(client):
    before = len(bootstrap(client)['donors'])
    bag = client.post('/api/donations',json={'anonymous':True,'donor':{'name':'Must not be saved','email':'private@example.com'}}).json()
    assert bag['donor_id'] is None and bag['anonymous']
    assert len(bootstrap(client)['donors']) == before
    assert client.post('/api/donations',json={'donor':{'name':'Test','contact_preference':'email'}}).status_code == 422
    assert client.post('/api/donations',json={'donor':{'name':'Test','contact_preference':'phone'}}).status_code == 422
    new_bag(client, False)
    assert len(bootstrap(client)['donors']) == before+1

def test_intake_details_and_saved_item_label(client, monkeypatch):
    intake = {'anonymous': True, 'location': 'Times Square', 'donation_type': 'Accessories & Footwear'}
    assert client.post('/api/donations', json={**intake, 'location': 'Other'}).status_code == 422
    assert client.post('/api/donations', json={**intake, 'donation_type': 'Other'}).status_code == 422
    response = client.post('/api/donations', json=intake)
    assert response.status_code == 201
    bag = bag_action(client, bag_action(client, response.json(), 'dispatch'), 'receive')
    assert bag['dropoff_location'] == intake['location']
    assert bag['donation_type'] == intake['donation_type']
    bag_label = client.get('/api/labels', params={'ids': bag['id']}).text
    assert '<body class="single-label credit-card">' in bag_label
    assert 'class="bag-label"' in bag_label
    assert 'Print labels / Save PDF' in bag_label and bag['reference'] in bag_label
    assert '@page{size:85.6mm 53.98mm;margin:0}' in bag_label

    response = create_item(client, bag, 'Clean')
    assert response.status_code == 201
    item_id = response.json()['id']
    with module.SessionLocal() as db:
        saved_svg = db.get(module.Item, item_id).label_svg
    assert saved_svg.startswith('<svg')
    android_batch = client.get('/api/labels', params={'ids': f"{bag['id']},{item_id}", 'paper': 'index-card'})
    assert android_batch.status_code == 200
    assert '<body class="index-card">' in android_batch.text
    assert '@page{size:5in 3in;margin:0}' in android_batch.text
    assert saved_svg in android_batch.text

    def unexpected_generation(_):
        pytest.fail('A saved item QR should be reused on reprint')

    monkeypatch.setattr(module, 'qr_svg', unexpected_generation)
    label = client.get('/api/labels', params={'ids': item_id})
    assert label.status_code == 200
    assert '<body class="single-label credit-card">' in label.text
    assert 'class="item-label"' in label.text
    assert '@page{size:85.6mm 53.98mm;margin:0}' in label.text
    assert saved_svg in label.text


def test_inventory_edit_and_confirmed_delete(client):
    bag = sorting_bag(client)
    item = create_item(client, bag).json()
    path = f"/api/items/{item['id']}"
    changes = {'title': 'Cotton shirt', 'location': 'Shelf 3', 'notes': 'Blue', 'version': item['version']}
    response = client.patch(path, json=changes)
    assert response.status_code == 200
    edited = response.json()
    assert edited['title'] == 'Cotton shirt' and edited['location'] == 'Shelf 3'
    assert edited['status'] == item['status'] and edited['reference'] == item['reference']
    assert edited['details']['destination'] == item['details']['destination']
    assert client.request('DELETE', path, json={'confirmation': 'delete', 'version': edited['version']}).status_code == 422
    assert client.request('DELETE', path, json={'confirmation': 'DELETE', 'version': item['version']}).status_code == 409
    deleted = client.request('DELETE', path, json={'confirmation': 'DELETE', 'version': edited['version']})
    assert deleted.status_code == 200 and deleted.json()['archived']
    assert client.get('/api/labels', params={'ids': item['id']}).status_code == 404
    assert client.patch(path, json=changes).status_code == 404
    assert any(event['entity_id'] == item['id'] and event['message'] == 'Item deleted from inventory'
               for event in bootstrap(client)['events'])


def test_bag_lifecycle_and_qr(client):
    bag = new_bag(client)
    assert create_item(client, bag).status_code == 409
    assert bag['status'] == 'received'
    assert client.post(f'/api/donations/{bag["id"]}/action',json={'action':'receive','version':bag['version']}).status_code == 409
    bag = bag_action(client, bag, 'dispatch')
    bag = bag_action(client, bag, 'receive')
    assert client.post(f'/api/donations/{bag["id"]}/action',json={'action':'finish','version':bag['version']}).status_code == 422
    r = create_item(client, bag)
    assert r.status_code == 201
    item = r.json()
    labels = client.get('/api/labels',params={'ids':bag['id']+','+item['id']})
    assert labels.status_code == 200
    assert labels.text.count('<svg') == 2
    assert 'private@example.com' not in labels.text
    assert client.get('/api/resolve',params={'code':f'https://shop.test/track/{item["id"]}'}).json()['id'] == item['id']
    assert client.get('/api/resolve',params={'code':bag['reference']}).json()['id'] == bag['id']
    bag = next(b for b in bootstrap(client)['donations'] if b['id']==bag['id'])
    assert bag_action(client,bag,'finish')['status'] == 'processed'

def test_clothing_validation_and_photo_upload(client):
    bag = sorting_bag(client)
    cause = bootstrap(client)['causes'][0]['id']
    values = dict(title='Cotton shirt',brand='Demo',condition='good',location='A-01',cause_id=cause,materials=[{'name':'Cotton','percent':100}])
    assert create_item(client,bag,'Re-sale',**values).status_code == 422
    photos=[]
    for color in ['red','green','blue']:
        stream=io.BytesIO()
        Image.new('RGB',(20,20),color).save(stream,'JPEG')
        r=client.post('/api/uploads',data={'donation_id':bag['id']},files={'file':('test.jpg',stream.getvalue(),'image/jpeg')})
        assert r.status_code == 201
        photos.append(r.json()['filename'])
    values['photos']=photos
    values['materials']=[{'name':'Cotton','percent':55},{'name':'Nylon','percent':35}]
    assert create_item(client,bag,'Re-sale',**values).status_code == 422
    values['materials'][1]['percent']=45
    r=create_item(client,bag,'Re-sale',**values)
    assert r.status_code==201,r.text
    assert client.post('/api/uploads',data={'donation_id':bag['id']},files={'file':('bad.svg',b'<svg/>','image/svg+xml')}).status_code == 422
    for filename in photos:
        assert client.get('/api/photos/'+filename).headers['content-type']=='image/jpeg'
        with module.SessionLocal() as db:
            stored=db.get(module.ItemPhoto,filename)
            assert stored.item_id==r.json()['id'] and stored.donation_id==bag['id']
            assert stored.content.startswith(b'\xff\xd8')
        assert not (module.UPLOADS/filename).exists()

@pytest.mark.parametrize('item_type',['jewellery','ornament'])
def test_broader_resale_types(client,item_type):
    bag=sorting_bag(client)
    cause=bootstrap(client)['causes'][0]['id']
    response=create_item(client,bag,'Re-sale',item_type=item_type,title='Test '+item_type,condition='good',location='Shelf 2',cause_id=cause)
    assert response.status_code==201,response.text
    assert response.json()['item_type']==item_type

@pytest.mark.parametrize('item_type',['shoes','hat','homeware','bag','other'])
def test_restricted_types_follow_appropriate_routes(client,item_type):
    bag=sorting_bag(client)
    cause=bootstrap(client)['causes'][0]['id']
    response=create_item(client,bag,'Re-sale',item_type=item_type,title='Test item',condition='good',location='Shelf 2',cause_id=cause)
    assert response.status_code==(201 if item_type in {'shoes', 'bag'} else 422)
    for category in ['Mend', 'Clean', 'Dispose']:
        assert create_item(client, bag, category, item_type=item_type).status_code == 201
    expected = 201 if item_type in {'shoes', 'bag'} else 422
    assert create_item(client, bag, 'Donate', item_type=item_type).status_code == expected

@pytest.mark.parametrize('category',['Re-sale','Donate','Mend','Clean'])
def test_toys_are_not_accepted(client,category):
    bag=sorting_bag(client)
    response=create_item(client,bag,category,item_type='toy')
    assert response.status_code==422
    assert 'Toys are not accepted' in response.text

def test_demo_seed_replaces_old_toys_without_changing_real_items(client):
    from backend.seed import seed
    data = bootstrap(client)
    assert {i['item_type'] for i in data['items']} <= {'clothing', 'belt', 'shoes', 'scarf', 'luxury', 'book', 'textiles'}
    recycling_bags = {b['id'] for b in data['donations'] if b['donation_type'] == 'Recyclable Textiles'}
    assert recycling_bags
    assert all((i['donation_id'] in recycling_bags) == (i['item_type'] == 'textiles') for i in data['items'])
    bag=sorting_bag(client)
    with module.SessionLocal() as db:
        demo=module.Item(donation_id=bag['id'],category='Donate',item_type='toy',title='Wooden toy',status='awaiting_donation',details={'notes':'Fictional demo item'})
        real=module.Item(donation_id=bag['id'],category='Dispose',item_type='toy',title='Wooden toy',status='awaiting_disposal',details={'notes':'Staff record'})
        db.add_all([demo,real]);db.commit()
        demo_id,reference,real_id=demo.id,demo.reference,real.id
        seed(db)
        assert demo.title=='Cotton scarf' and demo.item_type=='scarf'
        assert demo.id==demo_id and demo.reference==reference and demo.donation_id==bag['id']
        assert real.title=='Wooden toy' and real.item_type=='toy' and real.id==real_id
        seed(db)
        assert demo.title=='Cotton scarf'

def test_old_prohibited_resale_stock_is_rerouted_without_losing_bag_identity(client):
    bag=sorting_bag(client)
    with module.SessionLocal() as db:
        item=module.Item(donation_id=bag['id'],category='Re-sale',item_type='toy',title='Legacy toy',status='available',listed_online=True,details={})
        db.add(item);db.commit();key=item.id;reference=item.reference
        module.enforce_resale_policy(db);db.commit()
    item=next(i for i in bootstrap(client)['items'] if i['id']==key)
    assert item['status']=='awaiting_sort' and not item['listed_online']
    assert item['reference']==reference and item['donation_id']==bag['id']
    response=client.put(f'/api/items/{key}/classify',params={'version':item['version']},json={'donation_id':bag['id'],'category':'Dispose','item_type':'toy','disposal_method':'Approved waste collection'})
    assert response.status_code==200,response.text
    assert response.json()['id']==key

def test_camera_photos_stay_with_original_donor_and_bag(client, monkeypatch):
    bag=new_bag(client,False)
    bag=bag_action(client,bag_action(client,bag,'dispatch'),'receive')
    stream=io.BytesIO()
    Image.new('RGB',(20,20),'green').save(stream,'JPEG')
    captured=client.post('/api/uploads',data={'donation_id':bag['id']},files={'file':('capture.jpg',stream.getvalue(),'image/jpeg')})
    assert captured.status_code==201,captured.text
    photo=captured.json()
    assert photo['donor_id']==bag['donor_id']
    other_bag=sorting_bag(client)
    assert create_item(client,other_bag,photos=[photo['filename']]).status_code==422
    item=create_item(client,bag,photos=[photo['filename']]).json()
    assert item['donation_id']==bag['id']
    assert create_item(client,bag,photos=[photo['filename']]).status_code==422
    with module.SessionLocal() as db:
        stored=db.get(module.ItemPhoto,photo['filename'])
        assert stored.item_id==item['id']
        assert db.get(module.Donation,stored.donation_id).donor_id==bag['donor_id']
    assert client.get('/api/resolve',params={'code':bag['reference']}).json()=={'kind':'donation','id':bag['id']}
    encoded=[]
    original_qr=module.qr_svg
    def capture_qr(url):
        encoded.append(url)
        return original_qr(url)
    monkeypatch.setattr(module,'qr_svg',capture_qr)
    label=client.get('/api/labels',params={'ids':bag['id']})
    assert label.status_code==200 and bag['reference'] in label.text
    assert encoded[0].endswith('/track/'+bag['id'])

@pytest.mark.parametrize('category',['Mend','Clean'])
def test_service_return_preserves_item_identity(client,category):
    bag = sorting_bag(client)
    item = create_item(client,bag,category).json()
    original_id, original_ref = item['id'],item['reference']
    item = item_action(client,item,'send')
    assert item['status'] == 'in_service'
    item = item_action(client,item,'return')
    assert item['status'] == 'awaiting_sort'
    r = client.put(f'/api/items/{item["id"]}/classify',params={'version':item['version']},json={'donation_id':bag['id'],'category':'Donate','item_type':'clothing','destination':'Safe Haven'})
    assert r.status_code == 200,r.text
    assert r.json()['id'] == original_id and r.json()['reference'] == original_ref
    item = item_action(client,r.json(),'donate')
    assert item['status'] == 'donated'
    assert len([e for e in bootstrap(client)['events'] if e['entity_id']==original_id])==5

def test_book_sale_customer_and_duplicate_prevention(client):
    bag=sorting_bag(client)
    cause=bootstrap(client)['causes'][0]['id']
    values=dict(item_type='book',title='Test book',author='Test author',condition='good',location='Book shelf',cause_id=cause)
    item=create_item(client,bag,'Re-sale',**values).json()
    customer=client.post('/api/customers',json={'name':'Test customer','email':'customer@example.com'}).json()
    export=client.get(f'/api/items/{item["id"]}/shopify-export').json()
    assert export['mode']=='draft_only' and 'donor' not in export
    assert export['currency']=='AED'
    payload={'version':item['version'],'amount_minor':1250,'currency':'AED','customer_id':customer['id'],'location':'The Palm'}
    for currency in ['GBP','USD','EUR']:
        assert client.post(f'/api/items/{item["id"]}/sale',json={**payload,'currency':currency}).status_code==422
    sale=client.post(f'/api/items/{item["id"]}/sale',json=payload)
    assert sale.status_code==201,sale.text
    assert sale.json()['cause_id']==cause
    assert sale.json()['currency']=='AED'
    assert sale.json()['location']=='The Palm'
    assert next(row for row in bootstrap(client)['sales'] if row['id']==sale.json()['id'])['location']=='The Palm'
    assert client.post(f'/api/items/{item["id"]}/sale',json=payload).status_code==409
    current=next(x for x in bootstrap(client)['items'] if x['id']==item['id'])
    assert current['status']=='sold' and not current['listed_online']

def test_aed_is_default_and_old_fictional_sales_are_updated_without_changing_amount(client):
    assert module.SaleInput(version=1,amount_minor=1250).currency=='AED'
    with module.SessionLocal() as db:
        sale=db.scalar(select(module.Sale))
        original=sale.amount_minor
        sale.currency='GBP'
        db.commit()
        module.normalize_demo_sale_currency(db)
        db.commit()
        assert sale.currency=='AED' and sale.amount_minor==original
    assert all(s['currency']=='AED' for s in bootstrap(client)['sales'])


def test_demo_locations_and_sales_are_backfilled_without_duplicates(client):
    from backend.seed import DEMO_DROPOFFS, assign_demo_locations_and_sales

    data = bootstrap(client)
    assert {bag['dropoff_location'] for bag in data['donations']} == set(DEMO_DROPOFFS)
    assert {item['location'] for item in data['items']} == set(DEMO_DROPOFFS)
    assert {sale['location'] for sale in data['sales']} == set(DEMO_DROPOFFS)
    assert len(data['sales']) == 6 and all(sale['customer_id'] for sale in data['sales'])

    with module.SessionLocal() as db:
        sale = db.scalar(select(module.Sale))
        item = db.get(module.Item, sale.item_id)
        bag = db.get(module.Donation, item.donation_id)
        expected_site = bag.dropoff_location
        sale.location = bag.dropoff_location = None
        item.location = 'A-01 / Shelf 01'
        db.commit()
        assign_demo_locations_and_sales(db)
        db.commit()
        assert sale.location == item.location == bag.dropoff_location == expected_site
        assign_demo_locations_and_sales(db)
        db.commit()
    assert len(bootstrap(client)['sales']) == 6

def test_disposal_and_stale_updates(client):
    bag=sorting_bag(client)
    item=create_item(client,bag,'Dispose').json()
    moved=client.post(f'/api/items/{item["id"]}/action',json={'action':'move','version':item['version'],'location':'Disposal zone'}).json()
    assert moved['location']=='Disposal zone'
    assert client.post(f'/api/items/{item["id"]}/action',json={'action':'dispose','version':item['version']}).status_code==409
    assert item_action(client,moved,'dispose')['status']=='disposed'

def test_cause_fk_and_origin_protection(client):
    assert client.post('/api/donations',json={'donor':{'name':'Test','cause_ids':['not-a-cause']}}).status_code==404
    assert client.post('/api/customers',json={'name':'Blocked'},headers={'origin':'https://evil.test'}).status_code==403
    assert client.post('/api/causes',json={'name':'Local learning fund','description':'Books for children'}).status_code==201


def test_directory_edits_and_removal_preserve_history(client):
    cause = client.post('/api/causes', json={'name': 'Original cause'}).json()
    updated = client.put(f"/api/causes/{cause['id']}", json={'name': 'Updated cause'})
    assert updated.status_code == 200 and updated.json()['name'] == 'Updated cause'
    donor = client.post('/api/donors', json={'name': 'Test donor', 'cause_ids': [cause['id']]}).json()
    bag = client.post('/api/donations', json={'donor_id': donor['id']}).json()
    assert bag['donor_id'] == donor['id']
    details = {'name': 'Updated donor', 'phone': '+971 50 123 4567', 'contact_preference': 'phone'}
    assert client.put(f"/api/donors/{donor['id']}", json=details).json()['phone'] == details['phone']
    customer = client.post('/api/customers', json={'name': 'Test customer'}).json()
    assert client.put(f"/api/customers/{customer['id']}", json={**details, 'phone': ''}).status_code == 422
    assert client.put(f"/api/customers/{customer['id']}", json=details).json()['contact_preference'] == 'phone'
    for collection, row in [('causes', cause), ('donors', donor), ('customers', customer)]:
        assert client.delete(f"/api/{collection}/{row['id']}").json()['archived']
    assert client.post('/api/donations', json={'donor_id': donor['id']}).status_code == 422
    assert any(b['id'] == bag['id'] and b['donor_id'] == donor['id'] for b in bootstrap(client)['donations'])


def test_causes_are_private_to_admin(client, monkeypatch):
    cause = client.post('/api/causes', json={'name': 'Admin only fund'}).json()
    monkeypatch.setenv('ACTIVE_CAUSE_ID', cause['id'])
    bag = sorting_bag(client)
    client.post('/api/staff', json={'username': 'cause-user', 'name': 'User', 'password': 'first-password'})
    with TestClient(module.app) as user:
        assert user.post('/api/login', json={'email': 'cause-user', 'password': 'first-password'}).status_code == 200
        assert user.post('/api/donations', json={'donor': {'name': 'Donor', 'cause_ids': [cause['id']]}}).status_code == 403
        values = dict(item_type='book', title='Private cause book', author='Author', condition='good', location='Shelf')
        assert create_item(user, bag, 'Re-sale', **values, cause_id=cause['id']).status_code == 403
        response = create_item(user, bag, 'Re-sale', **values)
        assert response.status_code == 201
        item = response.json()
        assert 'cause_id' not in item
        workspace = bootstrap(user)
        assert workspace['causes'] == []
        assert 'active_cause_id' not in workspace and 'default_cause_id' not in workspace
        assert all('cause_id' not in row for row in workspace['items'] + workspace['sales'])
        assert all('cause_ids' not in row for row in workspace['donors'])
        assert user.get('/api/resolve', params={'code': item['id']}).json() == {'kind': 'item', 'id': item['id']}
        assert 'cause' not in user.get(f"/api/items/{item['id']}/shopify-export").json()
        admin_item = next(row for row in bootstrap(client)['items'] if row['id'] == item['id'])
        assert admin_item['cause_id'] == cause['id']
        assert client.get(f"/api/items/{item['id']}/shopify-export").json()['cause'] == cause['name']
        sale = user.post(f"/api/items/{item['id']}/sale", json={'version': item['version'], 'amount_minor': 1000}).json()
        assert 'cause_id' not in sale
        assert next(row for row in bootstrap(client)['sales'] if row['id'] == sale['id'])['cause_id'] == cause['id']


def test_transactional_thank_you_triggers_after_save(client, monkeypatch):
    sent = []
    monkeypatch.setattr(module.thank_you, 'send', lambda email, kind: sent.append((email, kind)))
    response = client.post('/api/donations', json={'donor': {'name': 'Email donor', 'email': 'donor@example.com'}})
    assert response.status_code == 201
    assert sent == [('donor@example.com', 'donation')]
    bag = response.json()
    assert client.post('/api/donations', json={'donor_id': bag['donor_id']}).status_code == 201
    assert len(sent) == 2
    assert client.post('/api/donations', json={'anonymous': True, 'donor_id': bag['donor_id']}).status_code == 201
    assert client.post('/api/donations', json={'donor': {'name': 'No email'}}).status_code == 201
    assert client.post('/api/donations', json={'donor': {'name': 'Bad email', 'email': 'invalid'}}).status_code == 422
    assert len(sent) == 2
    bag = bag_action(client, bag_action(client, bag, 'dispatch'), 'receive')
    customer = client.post('/api/customers', json={'name': 'Email customer', 'email': 'customer@example.com'}).json()
    cause = bootstrap(client)['causes'][0]['id']
    for customer_id in (customer['id'], None):
        item = create_item(client, bag, 'Re-sale', item_type='book', title='Book', author='Author',
                           condition='good', location='Shelf', cause_id=cause).json()
        body = {'version': item['version'], 'amount_minor': 1000, 'customer_id': customer_id}
        assert client.post(f"/api/items/{item['id']}/sale", json=body).status_code == 201
        assert client.post(f"/api/items/{item['id']}/sale", json=body).status_code == 409
    assert sent == [('donor@example.com', 'donation'), ('donor@example.com', 'donation'),
                    ('customer@example.com', 'purchase')]
