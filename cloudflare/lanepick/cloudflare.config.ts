import { defineConfig } from "cf/config";

// 纯静态站：没有 Worker 入口，只把 dist/ 里的文件当静态资源发布。
// 产物由 ../../python/lanepick/tools/build_page.py --web 生成，部署用 `cf deploy ./dist`。
export default defineConfig({
	worker: {
		name: "lanepick",
		// 与仓库里其他 Worker 保持一致的 workerd 支持日期，升级工具链后再调。
		compatibilityDate: "2026-11-23",
		domains: ["vs.guyuexuan.dpdns.org"],
		workersDev: true,
	},
});