// Vite emits these package resources with the app; PDFs never use a third-party viewer.
export const pdfAssets = import.meta.glob(
  "../../node_modules/pdfjs-dist/{cmaps,standard_fonts,wasm}/*",
  { eager: true, query: "?url", import: "default", exhaustive: true },
);
