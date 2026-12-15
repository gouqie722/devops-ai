import '@testing-library/jest-dom/vitest';
import { cleanup } from '@testing-library/react';
import { afterEach, vi } from 'vitest';

// jsdom 未实现 Ant Design 依赖的部分浏览器 API。
if (!window.matchMedia) {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    value: (query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    }),
  });
}

if (!('ResizeObserver' in window)) {
  class ResizeObserverStub {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  Object.defineProperty(window, 'ResizeObserver', { writable: true, value: ResizeObserverStub });
}

// jsdom 未实现 EventSource；测试通过 globalThis.__eventSources 取实例并派发事件。
if (!('EventSource' in window)) {
  class EventSourceStub extends EventTarget {
    readonly url: string;
    onopen: ((event: Event) => void) | null = null;
    onerror: ((event: Event) => void) | null = null;
    closed = false;
    constructor(url: string | URL) {
      super();
      this.url = String(url);
      const sources = ((globalThis as { __eventSources?: EventSourceStub[] }).__eventSources ??= []);
      sources.push(this);
    }
    close() {
      this.closed = true;
    }
  }
  Object.defineProperty(window, 'EventSource', { writable: true, value: EventSourceStub });
}

// antd 调用 getComputedStyle(elt, pseudoElt)，jsdom 不支持伪元素参数。
const originalGetComputedStyle = window.getComputedStyle.bind(window);
window.getComputedStyle = (elt: Element) => originalGetComputedStyle(elt);

afterEach(() => {
  cleanup();
  document.cookie.split(';').forEach((part) => {
    const name = part.split('=')[0]?.trim();
    if (name) document.cookie = `${name}=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/`;
  });
  window.localStorage.clear();
  window.sessionStorage.clear();
  (globalThis as { __eventSources?: unknown[] }).__eventSources = [];
});
