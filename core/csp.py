"""The few extra permissions pages with a 3D viewer need, and only those pages."""

from csp.decorators import csp_update

# The stylesheet inside static/vendor/model-viewer/model-viewer.min.js, by its hash, so inline
# styles stay blocked otherwise. A test recomputes it; update it along with the file.
MODEL_VIEWER_STYLE = "'sha256-PXtZZkJMMyc18o/DN1ZEFOJ2qEGq95IQbVaJFMOXOb0='"

allow_model_viewer = csp_update(
    {
        "style-src": [MODEL_VIEWER_STYLE],
        # Textures inside a .glb are unpacked to blob: addresses.
        "img-src": ["blob:"],
        "connect-src": ["blob:"],
        # Its built-in mesh decoder is WebAssembly. This doesn't allow eval() of JavaScript.
        "script-src": ["'wasm-unsafe-eval'"],
    }
)
