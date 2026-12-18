// Opt-in Console gateway for the pinned MCSManager panel. Keep the upstream private.
import Koa from "koa";
import { timingSafeEqual } from "crypto";
import users from "../service/user_service";
import { systemConfig } from "../setting";

function same(a:string,b:string):boolean {
  const x=Buffer.from(a),y=Buffer.from(b);
  return x.length===y.length && timingSafeEqual(x,y);
}
export default async function skyskiGateway(ctx:Koa.ParameterizedContext,next:()=>Promise<any>) {
  const secret=process.env.SKYSKI_MCSM_GATEWAY_KEY;
  if (!secret) return await next();
  const proof=ctx.get("X-Skyski-Mcsm-Gateway");
  const subject=ctx.get("X-Skyski-Subject");
  const epoch=ctx.get("X-Skyski-Session");
  const deny=()=>{ctx.status=403;ctx.body="Console gateway authorization required";};
  if (!/^[A-Za-z0-9_-]{32,128}$/.test(secret) || !same(proof,secret) ||
      !/^[A-Za-z0-9_-]{43}$/.test(subject) || !/^[a-f0-9]{64}$/.test(epoch) ||
      !systemConfig?.ssoEnabled || !systemConfig?.ssoOnlyMode || systemConfig?.prefix ||
      systemConfig?.enableApiKey) return deny();
  if (ctx.query.apikey || ctx.get("x-request-api-key") || !ctx.session) return deny();
  // Clear every authentication and pending OAuth field whenever the central login changes.
  const session=ctx.session;
  if (session["skyskiEpoch"]!==epoch || session["skyskiSubject"]!==subject) {
    for (const k of ["login","userName","uuid","role","token","ssoState","ssoNonce",
      "ssoCodeVerifier","ssoTimestamp","ssoRedirectUri","ssoBindSub","ssoBindTimestamp"])
      delete session[k];
    session["skyskiEpoch"]=epoch;session["skyskiSubject"]=subject;session.save();
  }
  const path=ctx.path.replace(/\/+$/,"").toLowerCase();
  if (["/api/auth/sso/bind","/api/auth/sso/bind-current","/api/auth/sso/unbind","/api/auth/install"].includes(path)) return deny();
  const user=users.getInstance(session["uuid"]||"");
  if (session["login"] && (!user || user.ssoSub!==subject || !user.ssoBound || user.permission<1)) {
    for (const k of ["login","userName","uuid","role","token"])delete session[k];
    session.save();
    return deny();
  }
  // The native callback checks the token's subject against the authenticated gateway.
  ctx.state.skyskiSubject=subject;
  return await next();
}
