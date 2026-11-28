"""Conservative checks for incident text; these cannot establish semantic truth."""
import re

INSUFFICIENT = 'Insufficient incident information. Please provide meaningful details about the issue before requesting AI analysis.'
TITLE_ERROR = 'Please enter a meaningful incident title.'
DESCRIPTION_ERROR = 'Please describe the actual issue, symptoms or error. A more detailed description is required.'
SYSTEM_ERROR = 'Please enter a meaningful affected system, or leave it blank.'
KEYBOARD = ('qwertyuiop', 'asdfghjkl', 'zxcvbnm', '1234567890')
PLACEHOLDER = {'asdf', 'asdfgh', 'qwerty', 'zxcv', 'lorem', 'ipsum', 'blah', 'testtest'}
TECH = {'api', 'dns', 'vpn', 'sql', 'ssh', 'tcp', 'ssl', 'tls', 'jwt', 'cpu', 'ram', 'ui', 'db', 'http', 'https', 'sso', 'mfa', '503', '502', '504', '404', '403', '401', '500'}
VAGUE = re.compile(r'^(?:the\s+)?(?:application|app|system|website|service|it)\s+(?:is\s+)?(?:not\s+working|broken|having\s+(?:an?\s+)?(?:issue|problem))(?:\s+(?:properly|correctly|right))?[.!\s]*$', re.I)

def usable_tokens(value):
    tokens = re.findall(r'[a-z0-9]+', value.lower())
    result = []
    for token in tokens:
        if len(token) < 2 or token in PLACEHOLDER or re.search(r'(.)\1{3}', token):
            continue
        if len(token) >= 4 and any(token in row or token in row[::-1] for row in KEYBOARD):
            continue
        if token in TECH or (re.search(r'[a-z]', token) and (re.search(r'[aeiouy]', token) or re.search(r'\d', token))):
            result.append(token)
    return result

def valid_title(value):
    return len(value.strip()) >= 4 and bool(usable_tokens(value))

def valid_description(value):
    return len(value.strip()) >= 8 and len(usable_tokens(value)) >= 2 and not VAGUE.fullmatch(value.strip())

def valid_system(value):
    return not value.strip() or bool(usable_tokens(value))
