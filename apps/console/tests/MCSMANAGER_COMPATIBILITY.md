# MCSManager upstream compatibility / 上游版本兼容性

2026-12-05, baseline and candidate are separate fixed source commits. The deployment baseline has not been switched.

| Status | Panel | Daemon | Upstream commit |
|---|---|---|---|
| Previously verified | 10.22.1 | 4.19.3 | `1316a5aff1d97d44f6187ed35af6f19a0b588089` |
| Candidate, pending CI | 10.22.2 | 4.19.4 | `da1cb82382750bbceed0783e54269cdf994042a6` |

Release: https://github.com/MCSManager/MCSManager/releases/tag/v10.22.2

Compared with the previously tested source (2026-11-30), the candidate adds five commits, affecting Docker process lifecycle code/tests, market dialog UI, and package versions/locks. The exact gateway patch target source files did not change in this comparison. Release notes describe additional fixes relative to the earlier release; do not confuse the release-to-release delta with our previously tested source-to-candidate delta.

Both fixed commits run the native OIDC and full real-panel/daemon/Chromium acceptance workflows with independent jobs and fail-fast disabled. The candidate additionally executes the upstream Docker reconnect and state regression tests. The upstream reconnect suite actually uses a real disposable node:22-alpine container and a simulated Docker transport outage. It requires a reachable Docker daemon and the image pre-pulled; CI checks both and runs a small isolated image probe. The real host-wide Docker service restart suite stays explicitly disabled. This is not a complete Console-browser Docker container acceptance. The previously verified official Minecraft 1.21.1 run is retained as historical evidence; ordinary pushes do not repeat it. Any later explicit Minecraft opt-in runs only on the candidate, not twice. No production upgrade or main merge is implied by this change. Promote the candidate only after inspecting all acceptance results.

旧版仍作为已验证基线；新版为待验收候选。两者分别执行原生 OIDC、真实面板与 daemon、终端、文件传输、权限隔离、会话撤销及 Chromium 全量验收；新版额外运行上游 Docker 状态/重连回归测试。其中重连测试实际运行临时 node:22-alpine 容器并模拟传输中断；CI 先拉取镜像并检查 Docker 可用性，不重启宿主 Docker 服务，也不视为完整 Console 浏览器容器验收。普通提交不重复 Minecraft 专项测试，生产版本与 main 不变。

## Direct fork source migration

The v10.22.2 upstream source + Console patch combination passed on Console commit `b03f17e38c504e25db981809b2873e09a350cd75`. The adapters have now been migrated into native sources on public fork SkyskiTown/MCSManager, develop commit `1e8d424c3de8b4d96797b82b1c5e57a2d45fa5fa`, based on upstream `da1cb82382750bbceed0783e54269cdf994042a6`. Candidate CI checks out that exact fork commit, without applying the patch again. Baseline CI continues to use the historical upstream checkout and adapter scripts. Those scripts are retained for old-version reproducibility, not for modifying the fork. The fork source regression and private Console full integration acceptance must both pass before promotion. No production release or master/main merge.

后续 MCSManager 的前端、Panel、Daemon 适配源码在 Fork 仓库直接维护；Console 只负责固定 Fork 提交、网关侧代码及联合验收。旧版补丁仅用于历史基线重现，候选 Fork 不重复打补丁。尚待本轮验收。

Fork follow-up candidate `bc032b76eaf3b185af83c69ddcdaa594f783510b` retains standalone upstream instance-detail permission error semantics and preserves explicit HTTP 403 in Console-managed mode. Full upstream integration regression now also runs before merging develop. Pending fresh native and managed CI; stable branch unchanged.

## Linux Docker release target

The requested release tag is v10.22.2-skyski, one-to-one with upstream. New Linux amd64 images and Compose deployment are tested in the fork, while this private repository runs existing real disk and Chromium acceptance directly against those images using host networking and isolated loopback listeners. Candidate source: `ce221a03d3c98f68fd70e7e39e9130bf18b4139d`. No production credentials are passed; Docker socket is not mounted. Release remains blocked until these results are inspected. Existing Minecraft host acceptance is historical; container Minecraft requires a separately opted-in run, and actual host-wide Docker daemon restart remains outside ordinary acceptance.

## Final Linux Docker release artifact acceptance

Fork candidate `320ae29ecd1420f146d3b6e6f2b9ecceeba9b5c5`, public Docker run 47511299121. Private joint CI loads the exact exported public artifact (SHA-256, source commit and image IDs checked), never silently substitutes a rebuild. The fork candidate verifies re-import, fresh Compose startup, recreation and cold backup/restore. Its Docker-specific updater refuses in-place official updates; the private tests exercise both actual authenticated upgrade routes. The explicitly requested remaining Docker Minecraft acceptance uses the previously accepted Minecraft EULA and the isolated 1.21.1 server, with Java PIDs checked in the daemon container PID namespace. No EULA opt-in for ordinary pushes. Cross-version upgrade to a nonexistent future release and unsupported nested host Docker administration are out of scope. Release is blocked until all required results, including the actual artifact and Minecraft run, have been verified.

## Single-container candidate

Fork source `eeadb619c23a7c7edf66d16ff11aa932dd6adae8`, all-in-one artifact run 47560043754. The private all-in-one acceptance workflow imports that exact verified artifact and runs the existing actual disk and browser/SSO assertions using the shipped single-container supervisor, fixed private host-network listeners and disposable configuration. Manual Java 17/21 persistence is independently checked in the fork's default bridge image acceptance. No new Minecraft EULA acceptance is implied; a further real game server run in the single-container variant requires explicit scoped approval. The previously released paired images remain unchanged until this candidate passes.

## Final one-shot Minecraft acceptance (all-in-one)

Operator approved the Minecraft EULA for this isolated Minecraft 1.21.1 test run only. The commit marker activates the optional job for this push. The exact previously accepted single-container artifact from run 47560043754 is imported and checked; Java 21 is supplied as a separately installed test runtime in /data/java/jdk-21, never bundled into the image. Verify the actual browser lifecycle, terminal commands, game status, restart, graceful stop and world save. Normal subsequent pushes do not opt in. The final native and manually installed Java lifecycle validation at run 47608439905 passed; the actual Minecraft result remains pending.
