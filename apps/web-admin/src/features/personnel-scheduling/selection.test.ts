import { describe, expect, it } from 'vitest';
import { mergePageSelection } from './selection';

describe('选择人员', () => {
  it('翻页保留已有勾选，可在返回原页后取消', () => {
    const a = { key: 'a' },
      b = { key: 'b' };
    expect(mergePageSelection([a], [b], ['a', 'b'])).toEqual([a, b]);
    expect(mergePageSelection([a, b], [a], ['b'])).toEqual([b]);
  });
});
