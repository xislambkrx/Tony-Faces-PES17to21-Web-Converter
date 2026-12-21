# Third-party software, models and assets

## Windows distribution

The executable distribution uses a dynamically loaded Python and Qt runtime. Wheel-supplied license files and third-party notices are collected under `licenses/` by the release script. Installed package versions are recorded in `requirements.lock`. The corresponding upstream source distributions are available from the projects and package index links below.

| Component | License information and source |
| --- | --- |
| CPython | PSF license and included third-party notices. [CPython](https://github.com/python/cpython) |
| PySide6, Qt and Shiboken | Published wheel metadata lists LGPL-3.0-only, GPL-2.0-only or GPL-3.0-only alternatives. Qt libraries are distributed as separate DLLs. [Qt for Python source](https://code.qt.io/cgit/pyside/pyside-setup.git/) · [Qt licensing](https://www.qt.io/licensing/open-source-lgpl-obligations) |
| NumPy and SciPy | BSD-family core licenses and component-specific notices, including bundled numerical libraries. [NumPy](https://github.com/numpy/numpy) · [SciPy](https://github.com/scipy/scipy) |
| OpenCV contrib Python | Apache 2.0 package with additional licenses for bundled components. [OpenCV Python packaging](https://github.com/opencv/opencv-python) |
| Pillow | MIT-CMU and additional notices supplied with the wheel. [Pillow](https://github.com/python-pillow/Pillow) |
| MediaPipe | Apache 2.0 toolkit. [MediaPipe](https://github.com/google-ai-edge/mediapipe) |
| ONNX Runtime | MIT and third-party notices. [ONNX Runtime](https://github.com/microsoft/onnxruntime) |
| PyOpenGL | BSD-style license. [PyOpenGL](https://github.com/mcfletch/pyopengl) |
| PyInstaller | GPL with a bootloader exception. [License and exception](https://pyinstaller.org/en/stable/license.html) |

## Downloads performed during setup

- Google MediaPipe Face Landmarker, Selfie Multiclass Segmenter and MobileNet V3 Small Image Embedder are fetched from versioned Google model locations. The face and segmentation model cards list Apache 2.0. The embedder uses Google's published model distribution. The application keeps the downloaded model files in the user's local cache. [Face model card](https://huggingface.co/litert-community/MediaPipe-FaceLandmarker) · [Segmentation model card](https://huggingface.co/litert-community/MediaPipe-ImageSegmenter-Selfie-Multiclass) · [Image Embedder documentation and model links](https://ai.google.dev/edge/mediapipe/solutions/vision/image_embedder)
- The CLIP ViT-B/32 quantized ONNX conversion declares MIT. Setup downloads the text and vision encoders. The source tree contains the fixed natural-language hairstyle labels and their tokenizer IDs. [Pinned model card](https://huggingface.co/Xenova/clip-vit-base-patch32/blob/6b7c523703ae26e39be4b03774966f8571c7f523/README.md) · [OpenAI CLIP license](https://github.com/openai/CLIP/blob/main/LICENSE)
- Microsoft texconv comes from the official DirectXTex release. DirectXTex uses MIT. The source checksum and executable download URL are in `components.json`. [Microsoft DirectXTex](https://github.com/microsoft/DirectXTex) · [May 2026 release](https://github.com/microsoft/DirectXTex/releases/tag/may2026)
- Portable Blender comes from the Blender Foundation release server with its published SHA-256 and its own licenses. The app invokes it as a separate background process. [Blender licenses](https://www.blender.org/about/license/) · [Official Blender 4.5 files](https://download.blender.org/release/Blender4.5/)
- Six original Python modules are fetched from the pinned `pes-file-tools` and `pes-fmdl-blender` repositories. The inspected revisions did not provide an explicit repository-wide license file. They are fetched directly from upstream for local use. The application distribution excludes those third-party module files and makes no assertion of redistribution rights. [pes-file-tools](https://github.com/the4chancup/pes-file-tools/tree/9cdfcc5ce902a8908a851787298cf8f79862a3c6) · [pes-fmdl-blender](https://github.com/the4chancup/pes-fmdl-blender/tree/231093d3a056176b8d6e33e79d13f5563b27b985)

## User-owned inputs

PES and related game assets belong to their respective rights holders. Templates, thumbnails derived from them, native output packages and photographs are user-local data. They are excluded from the distributable folder. Sider is a separate user installation. The implementation uses its documented file-based LiveCPK interface. [Sider 7](https://mapote.com/doc/sider/sider7/readme.html)

DECA and MICA were reviewed but are excluded from the shipped runtime and download manifest. Their scientific-research licenses and model-access conditions are documented by their authors. Development checks used NASA portraits as test inputs. Those photographs are also excluded from the distributable folder. [DECA](https://github.com/yfeng95/DECA/blob/master/LICENSE) · [MICA](https://github.com/Zielon/MICA/blob/master/LICENSE) · [NASA test portrait](https://images.nasa.gov/details/jsc2025e068207_alt)

