import { fireEvent, waitFor } from "@testing-library/react";
import { expect } from "vitest";

/** jsdom 不播放 CSS 动画；先证明弹窗开始退出，再模拟浏览器的动画结束事件。 */
export async function finishModalClose(dialog: HTMLElement) {
  await waitFor(() => expect(dialog).toHaveClass("ant-zoom-leave-active"));
  // jsdom 提供 WebKit 样式属性而没有 AnimationEvent，rc-motion 会监听该兼容事件。
  const eventName = "AnimationEvent" in window ? "animationend" : "webkitAnimationEnd";
  fireEvent(dialog, new Event(eventName, { bubbles: true }));
}
