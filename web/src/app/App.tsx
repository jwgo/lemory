import {Theme} from '@astryxdesign/core/theme';
import {ToastViewport} from '@astryxdesign/core/Toast';
import {MutationCache, QueryCache, QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {useEffect} from 'react';
import {ApiError} from '../api/client';
import {lemoryTheme} from '../themes/lemory/lemory';
import {useDensity, useResolvedMode} from './prefs';
import {ErrorBoundary} from './ErrorBoundary';
import {Shell} from './Shell';

// Any request that cannot reach the server makes the health probe check right
// away, so the reconnecting state shows within a second instead of at the next poll.
let probeAt = 0;
const probeHealth = (e: unknown) => {
  if (!(e instanceof ApiError) || e.status !== 0) return;
  const now = Date.now();
  if (now - probeAt < 2_000) return;
  probeAt = now;
  void queryClient.refetchQueries({queryKey: ['health']});
};

const queryClient: QueryClient = new QueryClient({
  queryCache: new QueryCache({onError: probeHealth}),
  mutationCache: new MutationCache({onError: probeHealth}),
  defaultOptions: {
    queries: {
      staleTime: 15_000,
      refetchOnWindowFocus: true,
      // a missing route or a 4xx will not fix itself by retrying
      // a missing route or a 4xx will not fix itself by retrying; offline waits for the health probe
      retry: (n, e) => !(e instanceof ApiError && (e.unavailable || e.status === 0 || (e.status >= 400 && e.status < 500))) && n < 2,
    },
  },
});

export function App() {
  const mode = useResolvedMode();
  const density = useDensity();
  useEffect(() => {
    const root = document.documentElement;
    root.style.colorScheme = mode;
    root.dataset.mode = mode;
    root.dataset.density = density;
    document.querySelectorAll('meta[name="theme-color"]').forEach((m) => m.setAttribute('content', mode === 'dark' ? '#141311' : '#F6F4EF'));
  }, [mode, density]);
  return (
    <QueryClientProvider client={queryClient}>
      <Theme theme={lemoryTheme} mode={mode}>
        <ErrorBoundary>
          <Shell />
        </ErrorBoundary>
        <ToastViewport position="bottomEnd" />
      </Theme>
    </QueryClientProvider>
  );
}

export {queryClient};
