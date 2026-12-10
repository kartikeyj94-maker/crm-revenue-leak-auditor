import re
from urllib.parse import urlparse


def normalize_domain(value):
    if not isinstance(value, str):
        return None

    value = value.strip().lower()

    if not value:
        return None

    if any(char.isspace() for char in value):
        return None

    if '://' not in value:
        value = 'https://' + value

    try:
        parsed = urlparse(value)
        domain = parsed.hostname
        port = parsed.port

        if port is not None and port == 0:
            return None

        if parsed.scheme not in ('http', 'https'):
            return None

        if parsed.username is not None:
            return None

        if not domain:
            return None

    except ValueError:
        return None

    domain = domain.removesuffix('.')

    domain = domain.removeprefix('www.')

    pattern = r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}'

    if len(domain) > 253:
        return None

    if not re.fullmatch(pattern, domain):
        return None

    return domain