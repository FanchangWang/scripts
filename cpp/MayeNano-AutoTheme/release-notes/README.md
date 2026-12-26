# Release notes

每个对外发布的版本一个文件，文件名为 `vX.Y.Z.md`，内容是该版本的更新说明。

约定：

- 只写本版本的变更，不要把“安装 / 反馈 / 最新版入口”写进来；
  这些由 `scripts/release.ps1` 在创建 release 时统一追加。
- 兼容性分界：**v3.0.0 及以上仅支持 Maye Nano 8.0+（SDK 5）**，release notes 必须明确写出“仅支持 8.0 及以上；7.x 及以下使用旧插件 v2.6.1”；`v2.6.1.md` 保留“最后一个支持 7.x 及以下版本”的兼容说明，v2.6.1 的 release 和安装包不要删除。
- 不要根据 commit 历史自动生成 release notes。
- 文件必须和版本号、DLL 在同一个 commit 中提交，然后再打 tag。
- 发布时由 `.github/workflows/mayenano-autotheme-release.yml` 读取并创建 GitHub Release。
- 手工补发或重跑时使用：

  ```powershell
  pwsh -NoProfile -File scripts\release.ps1 -Version X.Y.Z
  ```

  先加 `-DryRun` 可只做本地校验和打包，不调用 `gh`。
