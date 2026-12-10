"""Find UAE retail listings using staff-reviewed product text."""
import os
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit

import httpx


def key_file():
    return Path(os.getenv('RETAIL_LOOKUP_KEY_FILE') or '/run/givingflow-private/serpapi.key')


def enabled():
    return key_file().is_file()


def source_url(value):
    if not isinstance(value, str) or len(value) > 2000 or any(char.isspace() for char in value):
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme in ('https', 'http') and parsed.hostname and not (parsed.username or parsed.password):
            return value
    except ValueError:
        pass
    return None


def aed_fils(result, field):
    label = result.get(field)
    if not isinstance(label, str) or not re.search(r'(?<![a-z])AED(?![a-z])|د\s*\.\s*إ', label, re.IGNORECASE):
        return None
    try:
        fils = Decimal(str(result.get(f'extracted_{field}'))) * 100
        if fils.is_finite() and 0 < fils <= 100000000 and fils == fils.to_integral_value():
            return int(fils)
    except InvalidOperation:
        pass
    return None


def candidates(payload):
    matches = []
    seen = set()
    groups = [payload.get('shopping_results'), payload.get('inline_shopping_results')]
    categorized = payload.get('categorized_shopping_results')
    if isinstance(categorized, list):
        groups.extend(group.get('shopping_results') for group in categorized if isinstance(group, dict))
    for group in groups:
        for row in group if isinstance(group, list) else []:
            if not isinstance(row, dict) or row.get('second_hand_condition'):
                continue
            title, retailer = row.get('title'), row.get('source')
            if not isinstance(title, str) or not title.strip():
                continue
            if re.search(r'\b(?:pre[- ]?owned|second[- ]hand|refurbished|renewed|used)\b', title, re.IGNORECASE):
                continue
            link = source_url(row.get('link')) or source_url(row.get('product_link'))
            regular = aed_fils(row, 'price')
            previous = aed_fils(row, 'old_price')
            amount = previous or regular
            if not link or not amount or (link, amount) in seen:
                continue
            seen.add((link, amount))
            matches.append({
                'title': title[:240], 'retailer': retailer[:120] if isinstance(retailer, str) else '',
                'url': link, 'amount_fils': amount, 'previous_price': previous is not None,
            })
            if len(matches) == 5:
                return matches
    return matches


def search(query):
    key = key_file().read_text(encoding='utf-8-sig').strip()
    if not key:
        raise ValueError('Missing lookup key.')
    with httpx.Client(timeout=httpx.Timeout(8, connect=3), follow_redirects=False, trust_env=False) as client:
        response = client.get('https://serpapi.com/search.json', params={
            'engine': 'google_shopping', 'q': query, 'gl': 'ae', 'hl': 'en', 'api_key': key,
        })
        response.raise_for_status()
        payload = response.json()
    if not isinstance(payload, dict) or payload.get('error'):
        raise ValueError('Retail search did not return results.')
    return candidates(payload)
