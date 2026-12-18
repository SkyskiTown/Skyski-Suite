"""Strict local runtime configuration. Secrets come only from environment."""
import json
import re
from dataclasses import dataclass,field
from pathlib import Path
from msnp_login import ServerProfile
from msnp_wire import ProtocolError
from passport_twn import PassportTicketProvider

MSN=("selfhost","escargot","crosstalk")
PLATFORMS=(*MSN,"telegram")

class ConfigError(ValueError):
    pass

def object_keys(value,allowed):
    if not isinstance(value,dict) or set(value)-set(allowed):
        raise ConfigError("Unknown or invalid configuration fields")
    return value

def unique_pairs(items):
    result={}
    for k,v in items:
        if k in result:
            raise ConfigError("Duplicate configuration field")
        result[k]=v
    return result

def host(value):
    if not isinstance(value,str) or len(value)>253 or not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+",value):
        raise ConfigError("Expected exact lowercase DNS hostname")
    if any(len(label)>63 for label in value.split(".")):
        raise ConfigError("Invalid DNS label")
    return value

def hosts(value):
    if not isinstance(value,list) or not value or len(value)>32:
        raise ConfigError("Expected nonempty hostname allowlist")
    return frozenset(host(x) for x in value)

def ports(value):
    if (not isinstance(value,list) or not value or len(value)>16 or
            any(type(port) is not int or not 1<=port<=65535 for port in value)):
        raise ConfigError("Expected explicit valid port allowlist")
    return frozenset(value)

def secret(env,name):
    value=env.get(name,"")
    if not isinstance(value,str) or not value or len(value)>1024 or "\x00" in value:
        raise ConfigError("Missing or invalid required environment secret: "+name)
    return value

@dataclass(frozen=True)
class MSNConfig:
    name: str
    account: str
    password: str=field(repr=False)
    notification: ServerProfile
    initial_address: str
    switchboards: ServerProfile
    auth_host: str
    auth_url: str
    product_id: str
    product_key: str=field(repr=False)
    version: str

@dataclass(frozen=True)
class RuntimeConfig:
    data: Path
    msn: tuple
    telegram_token: str|None=field(repr=False)

def load(path,env):
    try:
        with Path(path).open(encoding="utf-8") as f:
            raw=json.load(f,object_pairs_hook=unique_pairs)
    except (OSError,UnicodeError,json.JSONDecodeError):
        raise ConfigError("Cannot read configuration") from None
    object_keys(raw,("data_dir",*PLATFORMS))
    data=raw.get("data_dir","data")
    if not isinstance(data,str) or not data or len(data)>4096 or "\x00" in data:
        raise ConfigError("Invalid data directory")
    data=(Path(path).resolve().parent/data).resolve()
    configs=[]
    # Private hosting is a separate namespace, not another alias of a public
    # provider. Never start both modes from the same runtime configuration.
    for name in MSN:
        flags=raw.get(name,{})
        if not isinstance(flags,dict):
            raise ConfigError("Invalid provider configuration")
    if raw.get("selfhost",{}).get("enabled") is True and any(
            raw.get(name,{}).get("enabled") is True for name in ("escargot","crosstalk")):
        raise ConfigError("Self-hosted MSN cannot run alongside legacy public providers")
    for name in MSN:
        fields=("enabled","allow_legacy_tcp","account","notification_hosts","notification_address","switchboard_hosts","auth_host","auth_url","product_id","version")
        x=object_keys(raw.get(name,{}),fields+("server_domain","notification_ports","switchboard_ports") if name=="selfhost" else fields)
        for k in ("enabled","allow_legacy_tcp"):
            if type(x.get(k,False)) is not bool:
                raise ConfigError("Expected boolean provider flags")
        if not x.get("enabled",False):
            continue
        if not x.get("allow_legacy_tcp",False):
            raise ConfigError("Explicit legacy TCP consent required: "+name)
        account=x.get("account")
        if not isinstance(account,str) or not re.fullmatch(r"[!-~]{3,254}",account) or account.count("@")!=1 or any(not s for s in account.split("@")):
            raise ConfigError("Invalid account")
        ns=ServerProfile(name,hosts(x.get("notification_hosts")),
            ports(x.get("notification_ports",[1863])))
        sb=ServerProfile(name,hosts(x.get("switchboard_hosts")),
            ports(x.get("switchboard_ports",[1863])))
        dest=x.get("notification_address")
        try:
            ns.destination(dest)
        except ProtocolError:
            raise ConfigError("Initial notification address not approved") from None
        ah=host(x.get("auth_host"))
        if name=="selfhost":
            # Explicit operator-owned DNS namespace. This validates the scope
            # of configured endpoints, not ownership or DNS infrastructure.
            domain=host(x.get("server_domain"))
            if any(h!=domain and not h.endswith("."+domain)
                   for h in ns.notification_hosts|sb.notification_hosts|{ah}):
                raise ConfigError("Self-hosted endpoints must belong to server_domain")
        url=x.get("auth_url")
        try:
            PassportTicketProvider(url,approved_host=ah)
        except ValueError:
            raise ConfigError("Invalid authentication endpoint") from None
        product=x.get("product_id")
        key=secret(env,name.upper()+"_PRODUCT_KEY")
        if not isinstance(product,str) or not re.fullmatch(r"[!-~]{1,128}",product) or not re.fullmatch(r"[!-~]{1,128}",key):
            raise ConfigError("Invalid legacy client identity")
        version=x.get("version","MSNP8")
        if version not in ("MSNP8","MSNP9"):
            raise ConfigError("Invalid protocol version")
        configs.append(MSNConfig(name,account,secret(env,name.upper()+"_PASSWORD"),ns,dest,sb,ah,url,product,key,version))
    if len(configs)==2:
        a,b=configs
        ha=a.notification.notification_hosts|a.switchboards.notification_hosts|{a.auth_host}
        hb=b.notification.notification_hosts|b.switchboards.notification_hosts|{b.auth_host}
        if ha & hb:
            raise ConfigError("Provider hostname allowlists must be disjoint")
        if a.password==b.password:
            raise ConfigError("Use different passwords for MSN services")
    tg=object_keys(raw.get("telegram",{}),("enabled",))
    if type(tg.get("enabled",False)) is not bool:
        raise ConfigError("Expected boolean Telegram flag")
    token=secret(env,"TELEGRAM_BOT_TOKEN") if tg.get("enabled",False) else None
    if token is not None and not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+",token):
        raise ConfigError("Invalid Telegram token format")
    return RuntimeConfig(data,tuple(configs),token)
