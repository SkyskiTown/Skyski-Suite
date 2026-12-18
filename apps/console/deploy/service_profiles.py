"""Produce staging client settings; never install or change live applications."""
import re
from urllib.parse import urlsplit

def settings(issuer,halo_host,mcsm_host,halo_secret,mcsm_secret):
    u=urlsplit(issuer)
    if u.scheme!='https' or not u.hostname or u.netloc!=u.hostname or u.path or u.query or u.fragment or not u.hostname.startswith('console.'):
        raise ValueError('Expected exact HTTPS Console issuer')
    domain=u.hostname[len('console.'):]
    for host in (halo_host,mcsm_host):
        if not isinstance(host,str) or not host.endswith('.'+domain) or not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',host[:-(len(domain)+1)]) or host in (u.hostname,'email.'+domain):raise ValueError('Use an explicit separate management host')
    if halo_host==mcsm_host or halo_secret==mcsm_secret:raise ValueError('Use separate clients and secrets')
    for secret in (halo_secret,mcsm_secret):
        if not isinstance(secret,str) or not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',secret):raise ValueError('Use random client secrets')
    h='https://'+halo_host+'/login/oauth2/code/sso';m='https://'+mcsm_host+'/api/auth/sso/callback'
    return {
        'console':{'halo':{'host':halo_host,'redirect_uri':h,'secret':halo_secret,'require_pkce':False,'halo_profile':True},
                   'mcsm':{'host':mcsm_host,'redirect_uri':m,'secret':mcsm_secret,'require_pkce':True}},
        'halo':{'clientId':'halo','clientSecret':halo_secret,'authorizationUrl':issuer+'/oidc/authorize','tokenUrl':issuer+'/oidc/token','userInfoUrl':issuer+'/oidc/userinfo','issuerUri':issuer,'jwkSetUri':issuer+'/oidc/jwks','scopes':'openid profile','userNameAttribute':'sub'},
        'mcsm':{'ssoEnabled':True,'ssoType':'oidc','ssoOnlyMode':True,'ssoAutoRedirect':True,'ssoProviderName':'Skyski Console','ssoIssuer':issuer,'ssoScopes':'openid profile','ssoClientId':'mcsm','ssoClientSecret':mcsm_secret,'ssoCallbackUrl':m,'ssoUserIdField':'sub','ssoTokenAuthMethod':'client_secret_basic'}
    }
