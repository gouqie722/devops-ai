import type { HealthResponse } from '../types/api';
import { request } from './client';

// 依赖异常时后端返回 503 + degraded 结构，同样按正常结果解析展示。
export function getHealth(): Promise<HealthResponse> {
  return request<HealthResponse>('/health', { acceptStatuses: [503] });
}
