import type { TextAreaProps } from "antd/es/input";

// Python/Pydantic limits count Unicode code points, not UTF-16 code units.
// Use Ant Design's composition-aware limiter instead of native maxlength.
export const reasonTextAreaProps = {
  showCount: true,
  count: {
    max: 1000,
    strategy: (value: string) => Array.from(value).length,
    exceedFormatter: (value: string, { max }: { max: number }) => Array.from(value).slice(0, max).join(""),
  },
} satisfies TextAreaProps;
