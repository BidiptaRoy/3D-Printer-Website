`model-viewer.min.js` from the npm package `@google/model-viewer` 4.4.0 (Apache-2.0), served from
here so pages need no third-party script. To update: `npm pack @google/model-viewer`, copy
`package/dist/model-viewer.min.js`, and delete its last line (`sourceMappingURL`), which
`collectstatic` would otherwise look for. If its built-in stylesheet changed, a test in
`catalog/tests/test_shop.py` fails and prints the new hash for `core/csp.py`.
