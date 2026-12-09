import { useCallback, useState } from 'react';

// 用于携带令牌或密码的提交动作：只在组件内部维护加载状态，
// 不把请求参数写入 React Query 的 Mutation 缓存。
export function useAsyncAction<A extends unknown[], R>(action: (...args: A) => Promise<R>) {
  const [pending, setPending] = useState(false);

  const run = useCallback(
    async (...args: A): Promise<R> => {
      setPending(true);
      try {
        return await action(...args);
      } finally {
        setPending(false);
      }
    },
    [action],
  );

  return { run, pending };
}
