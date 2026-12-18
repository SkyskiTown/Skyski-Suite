import pytest
from email import policy
from email.parser import BytesParser
from recipient_addresses import valid_address, recipient_addresses
from mailcore import compose
from workflow import valid_mail

@pytest.mark.parametrize('address,valid', [
 ('first.last+tag@example.co.uk', True), ('a@b.com', True),
 ('a..b@example.org', False), ('a@-example.org', False), ('a@b', False),
 ('a@@b.com', False), ('a@b.com.', False), ('a@b.123', False),
 ('a@b.xn--p1ai', True), ('<script>@x.com', False)])
def test_address_format(address, valid):
    assert valid_address(address) == valid

def test_multi_recipient_mime():
    value = 'a@example.org b@example.net、c@example.com.；d@example.co.uk。e@example.org'
    expected = ['a@example.org','b@example.net','c@example.com','d@example.co.uk','e@example.org']
    assert recipient_addresses(value) == expected
    assert valid_mail('gmail', value, 'Subject')
    raw, _ = compose('sender@example.org', value, 'Subject', 'Body')
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    assert [a.addr_spec for a in msg['To'].addresses] == expected

@pytest.mark.parametrize('value', ['', 'bad', 'a@example.org,invalid', 'a@example.org\nBcc: b@example.org', 'a@b.com.c@d.com'])
def test_invalid_address_rejected(value):
    with pytest.raises(ValueError):
        recipient_addresses(value)
    assert not valid_mail('gmail', value, 'Subject')
