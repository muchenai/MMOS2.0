// Local customer quotes. The monthly example has 22 agreed billing days in both sample months.
const timeQuotes: Record<number, { method: '包时' | '包天' | '包月'; price: number }> = {
  15: { method: '包时', price: 63.60 },
  104: { method: '包天', price: 508.80 },
  16: { method: '包月', price: 10560 },
};
export const sampleMonthlyDays = 22;
export function demoQuote(projectId: number) {
  return timeQuotes[projectId] ?? { method: '计件' as const, price: 5 };
}
export function timeBillingValue(projectId: number, settlementHours: number) {
  const {method, price} = timeQuotes[projectId];
  if (method === '包月') return settlementHours / 8 / sampleMonthlyDays * price;
  const hourlyPrice = method === '包天' ? price / 8 : price;
  return settlementHours * hourlyPrice / 1.06;
}
