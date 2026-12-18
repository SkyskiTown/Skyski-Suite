"""Validate and normalize bare mailbox addresses before review and MIME creation."""
import re

LOCAL = re.compile(r"[A-Za-z0-9!#$%&'*+/=?^_\x60{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_\x60{|}~-]+)*")
LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")
TLD = re.compile(r"(?:[A-Za-z]{2,63}|xn--[A-Za-z0-9-]{1,59})", re.I)
SEPARATOR = re.compile(r"[\s,，、;；。]+")

def valid_address(value):
    if not isinstance(value, str) or len(value) > 254 or value.count('@') != 1:
        return False
    local, domain = value.split('@')
    labels = domain.split('.')
    return (len(local) <= 64 and bool(LOCAL.fullmatch(local))
            and len(domain) <= 253 and len(labels) >= 2
            and all(LABEL.fullmatch(x) for x in labels)
            and bool(TLD.fullmatch(labels[-1])))

def recipient_addresses(value):
    if not isinstance(value, str) or len(value) > 1000 or '\r' in value or '\n' in value:
        raise ValueError('Invalid recipient header')
    result = []
    for address in filter(None, SEPARATOR.split(value)):
        if address.endswith('.') and valid_address(address[:-1]):
            address = address[:-1]
        if not valid_address(address):
            raise ValueError('Invalid recipient address')
        result.append(address)
    if not result:
        raise ValueError('Missing recipients')
    return result
