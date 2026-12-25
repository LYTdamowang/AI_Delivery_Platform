import {
  Children,
  createContext,
  isValidElement,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type AnchorHTMLAttributes,
  type MouseEvent,
  type ReactElement,
  type ReactNode,
} from 'react';

interface RouterContextValue {
  pathname: string;
  search: string;
  navigate: (to: string, opts?: { replace?: boolean }) => void;
}

const RouterContext = createContext<RouterContextValue>({
  pathname: '/',
  search: '',
  navigate: () => undefined,
});

const ParamsContext = createContext<Record<string, string | undefined>>({});
const OutletContext = createContext<ReactNode>(null);

function matchPath(pattern: string, pathname: string): Record<string, string> | null {
  if (pattern === '*') return {};
  const cleanPattern = pattern === '/' ? '/' : pattern.replace(/\/+$/, '');
  const cleanPath = pathname === '/' ? '/' : pathname.replace(/\/+$/, '');
  const pParts = cleanPattern.split('/').filter(Boolean);
  const aParts = cleanPath.split('/').filter(Boolean);
  if (pParts.length !== aParts.length) return null;
  const params: Record<string, string> = {};
  for (let i = 0; i < pParts.length; i += 1) {
    const pp = pParts[i];
    const ap = aParts[i];
    if (pp.startsWith(':')) {
      params[pp.slice(1)] = decodeURIComponent(ap);
    } else if (pp !== ap) {
      return null;
    }
  }
  return params;
}

export function BrowserRouter({ children }: { children: ReactNode }) {
  const [loc, setLoc] = useState(() => ({
    pathname: window.location.pathname,
    search: window.location.search,
  }));

  useEffect(() => {
    const onPop = () =>
      setLoc({ pathname: window.location.pathname, search: window.location.search });
    window.addEventListener('popstate', onPop);
    return () => window.removeEventListener('popstate', onPop);
  }, []);

  const navigate = useCallback((to: string, opts?: { replace?: boolean }) => {
    if (opts?.replace) window.history.replaceState({}, '', to);
    else window.history.pushState({}, '', to);
    setLoc({ pathname: window.location.pathname, search: window.location.search });
  }, []);

  const value = useMemo(() => ({ ...loc, navigate }), [loc, navigate]);
  return <RouterContext.Provider value={value}>{children}</RouterContext.Provider>;
}

export interface RouteProps {
  path?: string;
  element?: ReactNode;
  children?: ReactNode;
}

export function Route(_props: RouteProps) {
  return null;
}

export function Outlet() {
  return <>{useContext(OutletContext)}</>;
}

function findMatch(
  nodes: ReactNode,
  pathname: string,
): { element: ReactNode; params: Record<string, string> } | null {
  const list = Children.toArray(nodes);
  for (const node of list) {
    if (!isValidElement(node)) continue;
    const props = (node as ReactElement<RouteProps>).props;
    if (!props.path && props.children) {
      const inner = findMatch(props.children, pathname);
      if (inner) {
        return {
          params: inner.params,
          element: (
            <OutletContext.Provider value={inner.element}>
              {props.element ?? inner.element}
            </OutletContext.Provider>
          ),
        };
      }
      continue;
    }
    if (props.path) {
      const matched = matchPath(props.path, pathname);
      if (matched) {
        return { element: props.element ?? null, params: matched };
      }
    }
  }
  return null;
}

export function Routes({ children }: { children: ReactNode }) {
  const { pathname } = useContext(RouterContext);
  const matched = findMatch(children, pathname);
  if (!matched) return null;
  return (
    <ParamsContext.Provider value={matched.params}>{matched.element}</ParamsContext.Provider>
  );
}

export function useParams<T extends Record<string, string | undefined> = Record<string, string | undefined>>(): T {
  return useContext(ParamsContext) as T;
}

export function useNavigate() {
  return useContext(RouterContext).navigate;
}

export function useLocation() {
  const { pathname, search } = useContext(RouterContext);
  return { pathname, search };
}

export interface LinkProps extends Omit<AnchorHTMLAttributes<HTMLAnchorElement>, 'href'> {
  to: string;
  replace?: boolean;
}

export function Link({ to, replace, onClick, children, ...rest }: LinkProps) {
  const { navigate } = useContext(RouterContext);
  const handleClick = (e: MouseEvent<HTMLAnchorElement>) => {
    onClick?.(e);
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) {
      return;
    }
    e.preventDefault();
    navigate(to, { replace });
  };
  return (
    <a href={to} onClick={handleClick} {...rest}>
      {children}
    </a>
  );
}

export interface NavLinkProps extends Omit<LinkProps, 'className'> {
  end?: boolean;
  className?: string | ((state: { isActive: boolean }) => string);
}

export function NavLink({ to, end, className, ...rest }: NavLinkProps) {
  const { pathname } = useContext(RouterContext);
  const isActive = end
    ? pathname === to
    : pathname === to || (to !== '/' && pathname.startsWith(`${to}/`));
  const resolved = typeof className === 'function' ? className({ isActive }) : className;
  return <Link to={to} className={resolved} {...rest} />;
}
