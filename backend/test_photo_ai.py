import io
import json

import httpx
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
        assert 'api-key' not in request.headers
        output = dict.fromkeys(photo_ai.PhotoSuggestion.model_fields)
        output.update(item_type='clothing', title='Blue shirt', condition='good')
        return httpx.Response(200, json={'message': {'content': json.dumps(output)}})

    monkeypatch.setattr(photo_ai.httpx, 'Client', lambda **kw: transport_client(transport=httpx.MockTransport(reply), **kw))
    result = photo_ai.suggest(photo_ai.LocalVision('qwen2.5vl:3b'), [original.getvalue()])
    assert result['condition'] == 'good'
