import type { VNodeChild, VNode } from 'vue'

// Automatic JSX passes children through props to vue/jsx-runtime.
declare module '@vue/runtime-dom' {
  interface HTMLAttributes {
    children?: VNodeChild
    onVnodeMounted?: (v: VNode) => void
  }
  interface SVGAttributes {
    children?: VNodeChild
  }
}
