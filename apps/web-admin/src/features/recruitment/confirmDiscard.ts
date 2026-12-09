import { App, Modal } from "antd";

export function confirmDiscardIfDirty(
  dirty: boolean,
  onClose: () => void,
  confirmModal?: ReturnType<typeof App.useApp>["modal"],
) {
  if (!dirty) {
    onClose();
    return;
  }
  const launcher = confirmModal ?? Modal;
  launcher.confirm({
    title: "确认关闭当前表单？",
    content: "当前表单有未保存内容，确认关闭吗？",
    okText: "确认关闭",
    cancelText: "继续填写",
    onOk: onClose,
  });
}
