import { useEffect, useRef, useState } from 'react';
import { Alert, Button, Space } from 'antd';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
export function ProtectedValue({ load, label = '查看证件' }: {
  load: () => Promise<string>;
  label?: string
}) {
  const [value, setValue] = useState<string>();
  const [error, setError] = useState<string>();
  const [pending, setPending] = useState(false);
  const generation = useRef(0);
  useEffect(() => {
    const requestGeneration = generation;
    const clear = () => {
      generation.current++;
      setValue(undefined);
      setError(undefined);
      setPending(false);
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    window.addEventListener('pagehide', clear);
    return () => {
      requestGeneration.current++;
      window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
      window.removeEventListener('pagehide', clear);
    };
  }, []);
  return <Space>{value !== undefined ? <>
    <span>{value}</span>
    <Button onClick={() => {
      generation.current++;
      setValue(undefined);
    }}>隐藏</Button>
  </> : <Button loading={pending} onClick={async () => {
    const token = ++generation.current;
    setPending(true);
    setError(undefined);
    try {
      const result = await load();
      if (token === generation.current) setValue(result);
    }
    catch {
      if (token === generation.current) setError('查看失败');
    }
    finally {
      if (token === generation.current) setPending(false);
    }
  }}>{label}</Button>}{error && <Alert type='error' title={error} />}</Space>;
}
