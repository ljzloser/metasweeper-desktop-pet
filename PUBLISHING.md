# 发布约定

插件仓库名为 `metasweeper-desktop-pet`，GitHub topic 保持 `metasweeper-plugin`，插件市场版本 tag 使用 `metasweeper-v<version>`。包目录与稳定标识保持 `desktop_pet`，数据目录身份保持 `DesktopPetPlugin`。

## 插件发布

1. 完成测试与桌面验收，更新 `PluginInfo.version`、文档和发布说明。
2. 确认运行包包含内置宠物，不携带测试缓存、用户数据或本机配置。
3. 用户明确要求发布后，再提交、推送并创建匹配的 tag 和 Release；不要移动旧 tag。
4. 保留 GitHub topic；Gitee 镜像保留 `metasweeper-` 仓库名前缀及同名 tag。

## 宠物包发布

宠物包是独立 ZIP，不是新的 Python 插件。先校验配置、素材和触发器，生成预览后再打包。包内声明作者、版本、素材来源和许可证，禁止携带执行代码或用户数据。

代码 GPLv3 不自动覆盖外部素材。首发内置角色采用原创矢量资源，未知授权的网络图片不能冒称已获授权。
