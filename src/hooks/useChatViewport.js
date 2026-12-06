import { useLayoutEffect, useRef } from 'react';

// Safari's layout viewport can remain taller than the visible area when the
// keyboard opens. Size only this chat surface, without changing global styles.
export default function useChatViewport() {
  const pageRef = useRef(null);
  useLayoutEffect(() => {
    const viewport = window.visualViewport;
    const update = () => {
      if (!pageRef.current || (viewport && viewport.scale !== 1)) return;
      pageRef.current.style.setProperty('--ac-viewport-height', `${viewport?.height ?? window.innerHeight}px`);
      pageRef.current.style.setProperty('--ac-viewport-top', `${viewport?.offsetTop ?? 0}px`);
    };
    update();
    viewport?.addEventListener('resize', update);
    viewport?.addEventListener('scroll', update);
    window.addEventListener('resize', update);
    return () => {
      viewport?.removeEventListener('resize', update);
      viewport?.removeEventListener('scroll', update);
      window.removeEventListener('resize', update);
    };
  }, []);
  return pageRef;
}
