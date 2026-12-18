import type { BankAccount } from './api';

export const ACCOUNT_STATUS_TEXT: Partial<Record<string, string>> = { CLOSED: '已关闭', DISABLED: '停用' };
const statusSuffix = (status?: string | null) => { const text = ACCOUNT_STATUS_TEXT[status ?? '']; return text ? `（${text}）` : ''; };
const digits = (value?: string | null) => value?.replace(/\s+/g, '') ?? '';

/** Selectors never print a full account number: long numbers keep head and tail, short ones only the tail. */
export function maskAccountNumber(value?: string | null) {
  const number = digits(value);
  if (number.length > 8) return `${number.slice(0, 4)}…${number.slice(-4)}`;
  return number.length > 4 ? `…${number.slice(-4)}` : number;
}

/** Also the search text and hover title, so it carries the masked number only. */
export function accountOptionLabel(account: BankAccount) {
  const number = maskAccountNumber(account.account_number);
  return `${account.bank_name ?? ''} · ${account.name ?? ''}${account.company_name ? ' · ' + account.company_name : ''}${number ? ` · ${number}` : ''}${statusSuffix(account.status)}`;
}

/** One distinguishing token per account fits a narrow selector: the tail, else the holder name.
 * Status stays in the dropdown tag and the hover title so the selected value is not clipped. */
export function accountShortLabel(account: BankAccount) {
  const tail = digits(account.account_number).slice(-4);
  return `${account.bank_name ?? ''} · ${tail ? `尾号${tail}` : account.name ?? ''}`;
}
