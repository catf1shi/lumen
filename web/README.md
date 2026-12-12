# Lumen 机内菜单原型

在仓库根目录启动静态服务，打开 [本地预览](http://127.0.0.1:4173/)。默认进入照片格调。整个 `web/` 目录可以单独复制，运行时只加载目录内的资源。

```sh
python3 -m http.server 4173 --bind 127.0.0.1 --directory web
```

## 操作

| 操作 | 键盘 | 触控或鼠标 |
| --- | --- | --- |
| 换页 | 左右方向键 | 点分类、在取景画面左右滑动，或在分类栏滚动 |
| 预览 | 上下方向键 | 点选、上下滑动、滚轮滚动或横拖拨轮 |
| 确认 | Enter | 再点高亮项。勾选标记表示保存的选择 |
| 参考画面 | 按住空格 | 点「对比」后拖动分界线。点直方图切换亮度与彩色通道 |
| 取景、全屏、说明 | Q、F、I | 点取景框、全屏或信息图标 |
| 返回 | Esc | 点返回箭头或已勾选的选项，退出纯净取景可点画面 |

左右方向键在拨轮或分屏滑块获得焦点时调节相应控件。切换菜单会取消未确认的预览。浏览器拒绝原生全屏时，F 改为进出全窗取景。

## 模拟范围

- 菜单能力取自仓库的 `README.md`、`mods/README.md` 与文档 145。六页分别展示照片格调、MP4 Lite、ISP Clean、Flash Fast、Shutter Sound 以及 SD 卡插件和受保护设置。
- 照片格调用同一张取景图模拟色调差异。直方图根据各格调下整张样片的像素计算。试听由 Web Audio 合成。录制、画质和闪光只演示选项状态。
- 浏览器在 `localStorage` 的 `lumen.menu.v1` 保存确认的五项选择。系统页可重置这些选择。原型不访问相机、固件、SD 卡或麦克风。

## 本地素材

`assets/iris.svg` 为矢量光圈标记。Geist 与 Noto Sans SC 字体子集及其许可证在 `fonts/` 下。增加界面文字时需要检查子集的字形覆盖。

取景样片 `assets/coast.webp` 由内置 image_gen 工具生成并转码为 WebP。生成提示词如下。

> Create a single 3:2 landscape photographic film still, edge to edge, a quiet moment from an arthouse road movie shot on a 40mm cinema lens at a windswept volcanic coast. A young adult East Asian woman in a vivid vermilion orange technical windbreaker, hood down, is seen chest up from behind in three-quarter side profile looking to the right out to sea, her profile around 41% across and eyes 41% down, dark tousled chin-length hair blowing left with delicate backlit individual strands, warm rim light tracing her nose, cheek, and the crisp folds of her jacket; the rest of the composition opens into a magnificent softly receding coastline of layered dark cliffs at left, deep petrol-teal ocean and distant hazy headlands, luminous apricot late afternoon sky and a trail of molten sunlight sparkling on the waves on the right. Understated analogue cinematography, rich dark shadows with detail, soft highlight rolloff, fine organic grain, tactile, candid and natural, strong silhouette and striking color separation, generous breathing room above her head, photorealistic, no text, no borders, no graphics, no UI.
