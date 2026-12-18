"""Experimental Foxel integration for isolated authentication tests.

Requires a private, exclusively trusted Console proxy. Read-only staging mode;
not a complete Foxel installation or a production authentication plugin.
"""
from fastapi import HTTPException, Request
from starlette.responses import JSONResponse
from integrations.foxel_identity import FoxelIdentity

def install_readonly_gateway(app, identity: FoxelIdentity):
    # Import the actual pinned Foxel dependencies, not substitute user models.
    from domain.auth.service import get_current_user, get_current_active_user
    from domain.auth.types import User
    from models.database import UserAccount

    async def resolve(request: Request):
        uid=identity.local_id(request)
        user=await UserAccount.get_or_none(id=uid)
        if user is None or user.disabled:
            raise HTTPException(403,'Foxel account missing or disabled')
        return User(id=user.id,username=user.username,email=user.email,
                    full_name=user.full_name,disabled=user.disabled,is_admin=user.is_admin)

    class Guard:
        def __init__(self,app):
            self.app=app
        async def __call__(self,scope,receive,send):
            if scope['type']=='websocket':
                await send({'type':'websocket.close','code':1008})
                return
            if scope['type']!='http':
                await self.app(scope,receive,send)
                return
            request=Request(scope,receive=receive)
            try:
                identity.local_id(request)
            except HTTPException:
                await JSONResponse({'detail':'Console gateway and binding required'},status_code=403)(scope,receive,send)
                return
            path=scope.get('path','')
            # This initial adapter deliberately fails closed on all mutations.
            # Never allow a legacy password login/reset or registration in SSO mode.
            if scope['method'] not in ('GET','HEAD') or path.startswith('/api/auth/password-reset'):
                await JSONResponse({'detail':'Read-only Console staging mode'},status_code=403)(scope,receive,send)
                return
            # Prevent legacy Authorization values influencing the native audit layer
            # or another downstream identity resolver.
            scope={**scope,'headers':[(k,v) for k,v in scope['headers'] if k.lower()!=b'authorization']}
            await self.app(scope,receive,send)

    app.dependency_overrides[get_current_user]=resolve
    app.dependency_overrides[get_current_active_user]=resolve
    app.add_middleware(Guard)
