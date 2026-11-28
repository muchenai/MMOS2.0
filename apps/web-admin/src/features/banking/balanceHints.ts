/** Shown on the 确认期初 / 余额核对 buttons and inside their dialogs, so the two similar forms are not confused. */
export const BALANCE_HINTS = {
  opening: '设定账户的计算起点：账户余额 = 期初金额 + 期初日之后已记账的收支。确认后才能登记和导入流水，修改会影响账户余额。',
  reconcile: '填写截止日的银行实际余额，与系统账面余额对比并记录差额。只做记录，不修改余额，也不生成调整流水。',
} as const;
