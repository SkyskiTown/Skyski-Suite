"""Apply narrowly scoped gateway changes to the pinned, unmodified upstream checkout."""
import subprocess,sys,shutil
from pathlib import Path
PIN='1316a5aff1d97d44f6187ed35af6f19a0b588089'  # Previously verified baseline; not changed by candidate testing.
REVIEWED_PINS={PIN,'da1cb82382750bbceed0783e54269cdf994042a6'}  # Explicit v10.22.2 candidate, pending complete CI.
def edit(path,old,new):
    data=path.read_text(encoding='utf-8')
    if data.count(old)!=1:raise RuntimeError('Unexpected upstream context: '+str(path))
    path.write_text(data.replace(old,new),encoding='utf-8')
def main():
    root=Path(sys.argv[1]).resolve()
    if subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip() not in REVIEWED_PINS:raise RuntimeError('Unreviewed upstream version')
    if subprocess.check_output(['git','status','--porcelain'],cwd=root,text=True).strip():raise RuntimeError('Expected clean checkout')
    from mcsm_daemon_patch import apply_daemon
    apply_daemon(root)
    src=root/'panel/src'
    shutil.copyfile(Path(__file__).with_name('mcsm_gateway.ts'),src/'app/middleware/skyski_gateway.ts')
    edit(src/'app.ts','import { preCheckMiddleware }','import skyskiGateway from "./app/middleware/skyski_gateway";\nimport { preCheckMiddleware }')
    # The early native data-plane gate bypasses Koa sessions. Route managed transfers separately.
    shutil.copyfile(Path(__file__).with_name('mcsm_files.ts'),src/'app/service/skyski_files.ts')
    shutil.copyfile(Path(__file__).with_name('mcsm_chunks.ts'),src/'app/service/skyski_chunks.ts')
    edit(src/'app.ts','import ProxyDataPlane from','import { handleManagedFile } from "./app/service/skyski_files";\nimport ProxyDataPlane from')
    edit(src/'app.ts','  app.use(async (ctx, next) => {\n    if (\n      systemConfig?.dataPlane === DataPlaneMode.Proxy', '  app.use(async (ctx, next) => {\n    if (process.env.SKYSKI_MCSM_GATEWAY_KEY && ProxyDataPlane.matchRequest(ctx.method, ctx.path)) {\n      if (process.env.SKYSKI_MCSM_FILES_ENABLED === "1") { await handleManagedFile(ctx); return; }\n      ctx.status = 403;\n      ctx.body = "Console data-plane access is not enabled";\n      return;\n    }\n    if (\n      systemConfig?.dataPlane === DataPlaneMode.Proxy')
    # Managed sockets use a separate live identity gate and a dedicated terminal bridge.
    shutil.copyfile(Path(__file__).with_name('mcsm_socket.ts'),src/'app/service/skyski_socket.ts')
    edit(src/'app/service/socket_service.ts','import { TerminalBridge }','import { authorizeSocket, bindManagedSocket } from "./skyski_socket";\nimport { TerminalBridge }')
    edit(src/'app/service/socket_service.ts','      path: "/socket.io",','      path: "/socket.io",\n      transports: process.env.SKYSKI_MCSM_GATEWAY_KEY && process.env.SKYSKI_MCSM_SOCKET_ENABLED === "1" ? ["websocket"] : ["polling", "websocket"],\n      allowRequest: (req, callback) => { authorizeSocket(req).then(ok => callback(null, ok), () => callback(null, false)); },')
    edit(src/'app/service/socket_service.ts','      TerminalBridge.bindBrowserConnection(socket);','      if (process.env.SKYSKI_MCSM_GATEWAY_KEY) bindManagedSocket(socket);\n      else TerminalBridge.bindBrowserConnection(socket);')
    edit(src/'app/routers/instance_operate_router.ts','import GatewayToken from','import { bindStreamToken } from "../service/skyski_socket";\nimport GatewayToken from')
    edit(src/'app/routers/instance_operate_router.ts','      if (systemConfig?.dataPlane === DataPlaneMode.Proxy) {','      if (process.env.SKYSKI_MCSM_GATEWAY_KEY && (process.env.SKYSKI_MCSM_SOCKET_ENABLED !== "1" || systemConfig?.dataPlane !== DataPlaneMode.Proxy)) { ctx.status=403; ctx.body="Managed terminal is disabled"; return; }\n      if (systemConfig?.dataPlane === DataPlaneMode.Proxy) {')
    edit(src/'app/routers/instance_operate_router.ts','        ctx.body = {\n          password: token,\n          addr: browserFacingAddr(ctx),','        bindStreamToken(ctx.req, token, getUserUuid(ctx), daemonId, instanceUuid);\n        ctx.body = {\n          password: token,\n          addr: process.env.SKYSKI_MCSM_GATEWAY_KEY ? process.env.SKYSKI_MCSM_GATEWAY_HOST : browserFacingAddr(ctx),')
    edit(src/'app/routers/filemananger_router.ts','import GatewayToken from','import { bindFileToken } from "../service/skyski_files";\nimport GatewayToken from')
    # Return an explicit permission denial instead of the generic Error->500 serializer.
    edit(src/'app/routers/instance_admin_router.ts',"      if (!isHaveInstanceByUuid(getUserUuid(ctx), daemonId, instanceUuid))\n        throw new Error($t(\"TXT_CODE_permission.forbidden\"));","      if (!isHaveInstanceByUuid(getUserUuid(ctx), daemonId, instanceUuid)) {\n        ctx.status = 403;\n        ctx.body = $t(\"TXT_CODE_permission.forbidden\");\n        return;\n      }")
    # Reject direct daemon credentials in managed mode; only opt-in proxy-mode file grants.
    for op,target in [('download','fileName'),('upload','uploadDir')]:
        edit(src/'app/routers/filemananger_router.ts',f'      if (systemConfig?.dataPlane === DataPlaneMode.Proxy) {{\n        const token = GatewayToken.issueProxyToken({{\n          daemonId,\n          instanceUuid,\n          op: "{op}",',f'      if (process.env.SKYSKI_MCSM_GATEWAY_KEY && (process.env.SKYSKI_MCSM_FILES_ENABLED !== "1" || systemConfig?.dataPlane !== DataPlaneMode.Proxy)) {{ ctx.status=403; ctx.body="Managed file transfers are disabled"; return; }}\n      if (systemConfig?.dataPlane === DataPlaneMode.Proxy) {{\n        const token = GatewayToken.issueProxyToken({{\n          daemonId,\n          instanceUuid,\n          op: "{op}",')
        edit(src/'app/routers/filemananger_router.ts',f'          target: {target},\n          ttlSec: 120\n        }});\n        ctx.body = {{\n          password: token,\n          addr: browserFacingAddr(ctx),',f'          target: {target},\n          ttlSec: 120\n        }});\n        bindFileToken(ctx.req, token, getUserUuid(ctx), daemonId, instanceUuid, "{op}");\n        ctx.body = {{\n          password: token,\n          addr: process.env.SKYSKI_MCSM_GATEWAY_KEY ? process.env.SKYSKI_MCSM_GATEWAY_HOST : browserFacingAddr(ctx),')
    edit(root/'frontend/src/hooks/useSocketIo.ts','    multiplex: false,','    multiplex: false,\n    ...(new URL(parseForwardAddress(addr, "ws")).host === window.location.host ? { transports: ["websocket"] } : {}),')
    # The native UI buffers resize/detail frames before stream authentication.
    # Do not relax the gateway: gate every application frame on auth success.
    terminal=root/'frontend/src/hooks/useTerminal.ts'
    edit(terminal,"      isConnect.value = true;\n    });\n\n    socket.on(\"connect_error\"","      // Transport connection is not stream authorization.\n      isReady.value = false;\n      isConnect.value = false;\n    });\n\n    socket.on(\"connect_error\"")
    edit(terminal,"      console.error(\"[Socket.io] Connect error: \", addr, error);\n      isConnect.value = false;","      console.error(\"[Socket.io] Connect error: \", addr, error);\n      isReady.value = false;\n      isConnect.value = false;")
    edit(terminal,"        socket?.emit(\"stream/detail\", {});\n        events.emit(\"connect\");\n        isReady.value = true;","        isReady.value = true;\n        isConnect.value = true;\n        socket?.emit(\"stream/detail\", {});\n        socket?.emit(\"stream/resize\", { data: cachedSize });\n        events.emit(\"connect\");")
    edit(terminal,"        events.emit(\"error\", new Error(\"Stream/auth error!\"));","        isReady.value = false;\n        isConnect.value = false;\n        events.emit(\"error\", new Error(\"Stream/auth error!\"));")
    edit(terminal,"      console.warn(\"[Socket.io] reconnect:\", addr);\n      isConnect.value = true;","      console.warn(\"[Socket.io] reconnect:\", addr);\n      isReady.value = false;\n      isConnect.value = false;")
    edit(terminal,"      isConnect.value = false;\n      events.emit(\"disconnect\");","      isReady.value = false;\n      isConnect.value = false;\n      events.emit(\"disconnect\");")
    edit(terminal,"    socket?.emit(\"stream/resize\", {\n      data: cachedSize\n    });","    if (socket?.connected && isReady.value) socket.emit(\"stream/resize\", {\n      data: cachedSize\n    });")
    edit(terminal,"      socket?.emit(\"stream/write\", {","      if (!socket?.connected || !isReady.value) return;\n      socket.emit(\"stream/write\", {")
    edit(terminal,"    if (!socket?.connected) throw new Error(t(\"TXT_CODE_74443c8f\"));","    if (!socket?.connected || !isReady.value) throw new Error(t(\"TXT_CODE_74443c8f\"));")
    edit(terminal,"      if (socket?.connected) socket?.emit(\"stream/detail\", {});","      if (socket?.connected && isReady.value) socket.emit(\"stream/detail\", {});")
    # Native Axios adds its API session token to every request, even capability URLs.
    # Strip only the unrelated query token on native file transfer endpoints.
    edit(root/'frontend/src/services/apiService.ts',"  if (!config.params) config.params = {};\n  config.params.token = state.userInfo?.token;\n  return config;","  if (!config.params) config.params = {};\n  const target = new URL(config.url || \"\", window.location.href);\n  // The same-origin file data plane uses its own one-use, session-bound\n  // capability, not the native panel API query token. Never append that\n  // token to a data-plane URL (including cancellation and chunk pieces).\n  const isFileTransfer = /^\\/(?:upload-new|upload-piece|upload)\\/[^/]+$/.test(target.pathname);\n  if (isFileTransfer) {\n    delete config.params.token;\n  } else {\n    config.params.token = state.userInfo?.token;\n  }\n  return config;")
    # An old start watchdog must not mistake a deliberate restart/stop for a crash.
    terminal_widget=root/'frontend/src/widgets/instance/Terminal.vue'
    edit(terminal_widget,"let checkRunningTimer: NodeJS.Timeout;\nconst toOpenInstance = async () => {\n  if (checkRunningTimer) clearTimeout(checkRunningTimer);","let checkRunningTimer: NodeJS.Timeout | undefined;\nconst cancelStartupCheck = () => {\n  if (checkRunningTimer) clearTimeout(checkRunningTimer);\n  checkRunningTimer = undefined;\n};\nconst toOpenInstance = async () => {\n  cancelStartupCheck();")
    edit(terminal_widget,"    checkRunningTimer = setTimeout(() => {\n      if (terminalHook.isStopped.value) {","    checkRunningTimer = setTimeout(() => {\n      checkRunningTimer = undefined;\n      if (terminalHook.isStopped.value) {")
    edit(terminal_widget,"          await stopInstance().execute({","          // An intentional lifecycle transition must not trigger an old startup check.\n          cancelStartupCheck();\n          await stopInstance().execute({")
    edit(terminal_widget,"          await restartInstance().execute({","          // An intentional lifecycle transition must not trigger an old startup check.\n          cancelStartupCheck();\n          await restartInstance().execute({")
    edit(terminal_widget,"          await killInstance().execute({","          // An intentional lifecycle transition must not trigger an old startup check.\n          cancelStartupCheck();\n          await killInstance().execute({")
    edit(terminal_widget,"onUnmounted(() => {\n  if (checkRunningTimer) clearTimeout(checkRunningTimer);\n});","onUnmounted(cancelStartupCheck);")
    edit(src/'app.ts','  app.use(protocolMiddleware);','  app.use(skyskiGateway);\n  app.use(protocolMiddleware);')
    edit(src/'app/routers/sso_router.ts','      // Check if user is already bound','      if (process.env.SKYSKI_MCSM_GATEWAY_KEY && ctx.state.skyskiSubject !== sub) {\n        throw new Error("Console identity mismatch");\n      }\n\n      // Check if user is already bound')
    edit(src/'app/routers/sso_router.ts','      if (existingUser) {','      if (existingUser) {\n        if (process.env.SKYSKI_MCSM_GATEWAY_KEY && (!existingUser.ssoBound || existingUser.permission < 1)) {\n          throw new Error("Console account is disabled or unbound");\n        }')
    edit(src/'app/routers/sso_router.ts','      // Not bound yet - redirect to bind page','      if (process.env.SKYSKI_MCSM_GATEWAY_KEY) {\n        redirectToFrontend(ctx, "#/login?sso_error=console_account_unbound");\n        return;\n      }\n      // Not bound yet - redirect to bind page')
if __name__=='__main__':main()
