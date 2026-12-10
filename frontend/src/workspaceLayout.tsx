import { Ellipsis } from 'lucide-react';
import { useEffect, useLayoutEffect, useRef } from 'react';
import type { LucideIcon } from 'lucide-react';

type Destination<Page> = readonly [Page, LucideIcon];
export function BottomWorkspaceNav<Page extends string>({ primary, more, page, navigate }: {
  primary: Destination<Page>[]; more: Destination<Page>[]; page: Page; navigate: (page: Page) => void;
}) {
  const menu = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    function closeOutside(event: PointerEvent) {
      if (menu.current?.open && event.target instanceof Node && !menu.current.contains(event.target)) menu.current.open = false;
    }
    document.addEventListener('pointerdown', closeOutside);
    return () => document.removeEventListener('pointerdown', closeOutside);
  }, []);
  function go(destination: Page) {
    if (menu.current) menu.current.open = false;
    navigate(destination);
  }
  return <nav className="workspace-bottom-nav" aria-label="Mobile workspace" onKeyDown={event => {
    if (event.key === 'Escape' && menu.current?.open) {
      menu.current.open = false;
      menu.current.querySelector('summary')?.focus();
    }
  }}>
    {primary.map(([destination, Icon]) => <button key={destination} type="button"
      aria-current={page === destination ? 'page' : undefined} onClick={() => go(destination)}>
      <Icon size={20} aria-hidden="true"/><span>{destination}</span>
    </button>)}
    {more.length > 0 && <details ref={menu} className="workspace-more">
      <summary className={more.some(([destination]) => destination === page) ? 'current' : undefined}>
        <Ellipsis size={20} aria-hidden="true"/><span>More</span>
      </summary>
      <div className="workspace-more-list">
        {more.map(([destination, Icon]) => <button key={destination} type="button"
          aria-current={page === destination ? 'page' : undefined} onClick={() => go(destination)}>
          <Icon size={18} aria-hidden="true"/><span>{destination}</span>
        </button>)}
      </div>
    </details>}
  </nav>;
}

function topDialog() {
  return Array.from(document.querySelectorAll<HTMLElement>('[role="dialog"][aria-modal="true"]')).at(-1);
}

export function useWorkspaceDialog(onClose: () => void) {
  const ref = useRef<HTMLElement>(null);
  const close = useRef(onClose);
  close.current = onClose;
  useLayoutEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    const opener = document.activeElement;
    const focusFrame = window.requestAnimationFrame(() => {
      if (topDialog() === dialog && !dialog.contains(document.activeElement)) dialog.focus({ preventScroll: true });
    });
    function onKeyDown(event: KeyboardEvent) {
      if (!dialog || topDialog() !== dialog || event.defaultPrevented) return;
      if (event.key === 'Escape') {
        event.preventDefault();
        close.current();
      } else if (event.key === 'Tab') {
        const targets = Array.from(dialog.querySelectorAll<HTMLElement>(
          'button, a[href], input:not([type="hidden"]), select, textarea, summary, iframe, [tabindex]',
        )).filter(element => element.tabIndex >= 0 && !element.matches(':disabled') && element.getClientRects().length);
        const first = targets[0];
        const last = targets.at(-1);
        const active = document.activeElement;
        if (!first || !last) {
          event.preventDefault();
          dialog.focus();
        } else if (!dialog.contains(active) || active === dialog || (event.shiftKey ? active === first : active === last)) {
          event.preventDefault();
          (event.shiftKey ? last : first).focus();
        }
      }
    }
    document.addEventListener('keydown', onKeyDown);
    return () => {
      window.cancelAnimationFrame(focusFrame);
      document.removeEventListener('keydown', onKeyDown);
      if (opener instanceof HTMLElement && opener.isConnected && !dialog.contains(opener)) {
        const remainingDialog = topDialog();
        if (!remainingDialog || remainingDialog === dialog || remainingDialog.contains(opener)) opener.focus({ preventScroll: true });
      }
    };
  }, []);
  return ref;
}
