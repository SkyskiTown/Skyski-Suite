"""Foxel adapter foundation: validate proxy proof and explicit immutable-subject binding.

This module does not yet replace Foxel's authentication dependencies or issue business tokens.
Install only as part of the subsequent reviewed Foxel-side patch. Never expose the upstream.
"""
import hmac,json,re
from fastapi import HTTPException,Request

class FoxelIdentity:
    def __init__(self,secret,bindings):
        if not isinstance(secret,str) or not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',secret):raise ValueError('Invalid Foxel gateway secret')
        if not isinstance(bindings,dict):raise ValueError('Expected explicit subject-to-local-id mapping')
        for subject,uid in bindings.items():
            if not isinstance(subject,str) or not re.fullmatch(r'[A-Za-z0-9_-]{43}',subject) or type(uid) is not int or uid<=0:raise ValueError('Invalid Foxel binding')
        if len(set(bindings.values()))!=len(bindings):raise ValueError('One Console subject per local account')
        self.secret=secret;self.bindings=dict(bindings)
    def local_id(self,request:Request):
        proofs=request.headers.getlist('x-skyski-foxel-gateway')
        subjects=request.headers.getlist('x-skyski-subject')
        if len(proofs)!=1 or not hmac.compare_digest(proofs[0].encode(),self.secret.encode()) or len(subjects)!=1:raise HTTPException(403,'Console gateway required')
        uid=self.bindings.get(subjects[0])
        if uid is None:raise HTTPException(403,'Console account is not bound')
        return uid
    @classmethod
    def from_json(cls,secret,bindings):
        def unique(pairs):
            d={}
            for k,v in pairs:
                if k in d:raise ValueError('Repeated subject')
                d[k]=v
            return d
        return cls(secret,json.loads(bindings,object_pairs_hook=unique))
