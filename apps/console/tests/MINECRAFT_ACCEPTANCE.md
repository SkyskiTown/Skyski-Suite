# One-time Minecraft instance acceptance / 一次性 Minecraft 实例验收

Optional, not part of ordinary pushes. Official vanilla Minecraft Java 1.21.1 (Java 21, Mojang SHA-1 verified), disposable local-only world, no player login or production server data. Through the real Console/MCSManager Chromium UI: start, verify Java PID + server-list status, send a real command and verify its server log, restart and verify changed PID and readiness, stop and verify saved world and closed port. The existing generic browser and disk tests remain mandatory.

仅在操作人阅读并同意 https://www.minecraft.net/eula 后启用。普通提交不会下载或运行 Minecraft。GitHub 手动工作流可勾选 minecraft_eula_accepted；如果默认分支尚无此工作流，可在明确授权后使用一次提交信息标记 [minecraft-eula-accepted] 触发该次测试。无需合并 main。不要在日常提交使用该标记。测试只使用临时世界和本地端口，不接受任何游戏玩家连接，也不测试玩法或插件。
