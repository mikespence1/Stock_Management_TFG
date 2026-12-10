import io
import json

import httpx
import pytest
from pydantic import ValidationError
from PIL import Image

from backend import photo_ai
from backend import app as workspace


def test_azure_request_only_contains_clean_pixels_and_inventory_instructions(monkeypatch, tmp_path):
    key = tmp_path / 'key'
    key.write_text('test-only')
    catalog = tmp_path / 'catalog.json'
    catalog.write_text('[{"brand":"Test Brand","item_type":"clothing","retail_aed_fils":35000}]')
    monkeypatch.setenv('PHOTO_AI_RETAIL_CATALOG', str(catalog))
    original = io.BytesIO()
    Image.new('RGB', (8, 8)).save(original, 'JPEG', comment=b'contact@example.test')
    path = 'https://demo.openai.azure.com/openai/v1/chat/completions'
    original_client = httpx.Client

    def mock_provider(request):
        payload = json.loads(request.content)
        assert str(request.url) == path
        assert request.headers['api-key'] == 'test-only'
        assert set(payload) == {'model', 'messages', 'max_completion_tokens', 'response_format'}
        assert len(payload['messages']) == 1
        prompt, photo = payload['messages'][0]['content']
        assert prompt['type'] == 'text' and photo['type'] == 'image_url'
        import base64
        assert b'contact@example.test' not in base64.b64decode(photo['image_url']['url'].split(',')[1])
        output = dict.fromkeys(photo_ai.PhotoSuggestion.model_fields)
        output.update(item_type='clothing', brand='Test Brand', title='Blue shirt')
        return httpx.Response(200, json={'choices': [{'message': {'content': json.dumps(output)}}]})

    monkeypatch.setattr(photo_ai.httpx, 'Client', lambda **kw: original_client(transport=httpx.MockTransport(mock_provider), **kw))
    result = photo_ai.suggest((path, 'test-deployment', key), [original.getvalue()])
    assert result['title'] == 'Blue shirt' and result['retail_aed_fils'] == 35000


def test_provider_disabled_until_regional_deployment_confirmed(monkeypatch, tmp_path):
    key = tmp_path / 'key'
    key.write_text('test-only')
    monkeypatch.setenv('PHOTO_AI_KEY_FILE', str(key))
    monkeypatch.setenv('PHOTO_AI_ENDPOINT', 'https://demo.openai.azure.com/')
    monkeypatch.setenv('PHOTO_AI_DEPLOYMENT', 'demo')
    monkeypatch.setenv('PHOTO_AI_UAE_REGIONAL_CONFIRMED', 'false')
    assert photo_ai.settings() is None
    monkeypatch.setenv('PHOTO_AI_UAE_REGIONAL_CONFIRMED', 'true')
    assert photo_ai.settings()[1] == 'demo'


def test_chatgpt_import_accepts_fenced_json_without_calling_provider(monkeypatch):
    monkeypatch.setattr(workspace, 'pii_engine', object())
    output = dict.fromkeys(photo_ai.PhotoSuggestion.model_fields)
    output.update(item_type='clothing', title='Blue shirt')
    fenced = '\n'.join(('\x60\x60\x60json', json.dumps(output), '\x60\x60\x60'))
    result = workspace.import_photo_suggestion(workspace.ChatGPTSuggestionInput(result=fenced))
    assert result['title'] == 'Blue shirt'
    assert result['retail_aed_fils'] is None


def test_local_vision_uses_only_the_private_model_endpoint(monkeypatch):
    original = io.BytesIO()
    Image.new('RGB', (8, 8)).save(original, 'JPEG')
    transport_client = httpx.Client

    def reply(request):
        assert str(request.url) == 'http://photo-model:11434/api/chat'
        payload = json.loads(request.content)
        assert len(payload['messages'][0]['images']) == 1
        assert 'one materials entry per fibre' in payload['messages'][0]['content']
        assert 'Never round a blend to 100%' in payload['messages'][0]['content']
        assert 'api-key' not in request.headers
        output = dict.fromkeys(photo_ai.PhotoSuggestion.model_fields)
        output.update(item_type='clothing', title='Blue shirt', condition='good')
        return httpx.Response(200, json={'message': {'content': json.dumps(output)}})

    monkeypatch.setattr(photo_ai.httpx, 'Client', lambda **kw: transport_client(transport=httpx.MockTransport(reply), **kw))
    result = photo_ai.suggest(photo_ai.LocalVision('qwen2.5vl:3b'), [original.getvalue()])
    assert result['condition'] == 'good'


def photo_reply(**changes):
    reply = dict.fromkeys(photo_ai.PhotoSuggestion.model_fields)
    reply.update(item_type='clothing', title='Blue jeans')
    reply.update(changes)
    return reply


def test_chatgpt_import_keeps_label_composition_and_sourced_rrp(monkeypatch):
    monkeypatch.setattr(workspace, 'pii_engine', object())
    reply = photo_reply(
        colour='Dark Blue', condition='Excellent', material='Cotton',
        materials=[{'name': 'cotton', 'percent': 100}], materials_unknown=False,
        retail_aed_fils=35000, retail_source_url='https://retailer.example/jeans', retail_price_basis='exact',
    )
    result = workspace.import_photo_suggestion(workspace.ChatGPTSuggestionInput(result=json.dumps(reply)))
    assert result['colour'] == 'Blue'
    assert result['condition'] == 'excellent'
    assert result['material'] == 'Cotton'
    assert result['materials'] == [{'name': 'Cotton', 'percent': 100}]
    assert result['materials_unknown'] is False
    assert result['retail_aed_fils'] == 35000
    assert result['retail_source_url'] == reply['retail_source_url']
    assert result['retail_price_basis'] == 'exact'


@pytest.mark.parametrize('colour,expected', [('Dark Blue', 'Blue'), ('navy', 'Blue'), ('Light Gray', 'Grey'),
                                            ('Blue and white', 'Multicolour'), ('unrecognizable', None)])
def test_suggestion_colours_use_dropdown_values(colour, expected):
    result = photo_ai.normalize_suggestion(photo_ai.PhotoSuggestion(**photo_reply(title='Jeans', colour=colour)))
    assert result['colour'] == expected


def test_description_only_details_are_normalized_for_the_sorting_fields():
    reply = photo_reply(title='Clothing', colour=None, clothing_type=None, brand=None, materials_unknown=True,
                        description='Dark blue T-shirt with white buttons. Brand on label reads "Demo Brand". '
                                    'The care label lists Cotton 98.5%, Elastane 1.5%.')
    result = photo_ai.normalize_suggestion(photo_ai.PhotoSuggestion(**reply))
    assert result['colour'] == 'Blue'
    assert result['clothing_type'] == 'T-shirt'
    assert result['brand'] == 'Demo Brand'
    assert result['materials'] == [{'name': 'Cotton', 'percent': 98.5}, {'name': 'Elastane', 'percent': 1.5}]
    assert result['materials_unknown'] is False

    reply = photo_reply(title='Shirt', description='A shirt with green buttons and 100% cotton appearance.')
    result = photo_ai.normalize_suggestion(photo_ai.PhotoSuggestion(**reply))
    assert result['colour'] is None
    assert result['brand'] == ''
    assert result['materials'] == []


def test_readable_blend_preserves_percentages_and_unreadable_label_does_not_invent_them():
    blend = photo_ai.PhotoSuggestion(**photo_reply(description='Blue denim jeans.',
        materials=[{'name': 'Cotton', 'percent': 98}, {'name': 'Elastane', 'percent': 2}]))
    result = photo_ai.normalize_suggestion(blend)
    assert result['material'] == 'Mix of materials / Other'
    assert result['materials'] == [{'name': 'Cotton', 'percent': 98}, {'name': 'Elastane', 'percent': 2}]
    assert result['materials_unknown'] is False
    assert result['description'] == 'Blue denim jeans.\nMaterial composition: 98% Cotton, 2% Elastane.'
    unknown = photo_ai.normalize_suggestion(photo_ai.PhotoSuggestion(**photo_reply(material='Mix of materials / Other', materials=[], materials_unknown=True)))
    assert unknown['material'] == 'Mix of materials / Other'
    assert unknown['materials'] == [] and unknown['materials_unknown'] is True
    assert unknown['description'] == ''
    legacy = photo_ai.normalize_suggestion(photo_ai.PhotoSuggestion(**photo_reply(material='100% cotton')))
    assert legacy['materials'] == [{'name': 'Cotton', 'percent': 100}]
    assert legacy['description'] == 'Material composition: 100% Cotton.'


@pytest.mark.parametrize('material,description', [
    ('60% cotton, 40% modal', 'Blue T-shirt.'),
    (None, 'Blue T-shirt. Care label:\nCotton 60,5%\nModal 39,5%.'),
])
def test_complete_blend_is_recovered_from_explicit_label_text(material, description):
    result = photo_ai.normalize_suggestion(photo_ai.PhotoSuggestion(**photo_reply(
        material=material, description=description, materials_unknown=True,
    )))
    cotton = 60 if material else 60.5
    assert result['materials'] == [{'name': 'Cotton', 'percent': cotton}, {'name': 'Modal', 'percent': 100 - cotton}]
    assert f'{cotton:g}% Cotton, {100 - cotton:g}% Modal' in result['description']
    assert not result['materials_unknown']


def test_incomplete_composition_and_unsafe_retail_link_are_rejected():
    with pytest.raises(ValidationError):
        photo_ai.PhotoSuggestion(**photo_reply(materials=[{'name': 'Cotton', 'percent': 70}]))
    with pytest.raises(ValidationError):
        photo_ai.PhotoSuggestion(**photo_reply(retail_source_url='javascript:alert(1)'))


def test_unsourced_rrp_is_not_imported_and_direct_vision_does_not_set_its_own_price(monkeypatch):
    monkeypatch.delenv('PHOTO_AI_RETAIL_CATALOG', raising=False)
    reply = photo_ai.PhotoSuggestion(**photo_reply(retail_aed_fils=35000))
    assert photo_ai.normalize_suggestion(reply, allow_retail_lookup=True)['retail_aed_fils'] is None
    reply.retail_source_url = 'https://retailer.example/jeans'
    assert photo_ai.normalize_suggestion(reply)['retail_aed_fils'] is None
