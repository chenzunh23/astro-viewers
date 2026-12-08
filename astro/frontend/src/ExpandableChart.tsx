import React, { useEffect, useId, useRef, useState } from "react";

type Props = {
  title: string;
  subtitle?: string;
  metric: string;
  className?: string;
  legend?: React.ReactNode;
  children: (enlarged: boolean) => React.ReactNode;
};

export function ExpandableChart({
  title,
  subtitle,
  metric,
  className = "",
  legend,
  children,
}: Props) {
  const [expanded, setExpanded] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const titleId = useId();

  useEffect(() => {
    if (!expanded) return;
    const modal = dialog.current!;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    modal.showModal();
    return () => {
      modal.close();
      document.body.style.overflow = overflow;
      trigger.current?.focus({ preventScroll: true });
    };
  }, [expanded]);

  function content(enlarged: boolean) {
    return (
      <>
        <div className="metric-heading">
          <h2 id={enlarged ? titleId : undefined}>
            {title}
            {subtitle && <small>{subtitle}</small>}
          </h2>
          {enlarged ? (
            <button
              autoFocus
              onClick={() => setExpanded(false)}
              aria-label={`关闭放大 ${title}`}
            >
              收起 ✕
            </button>
          ) : (
            <button
              ref={trigger}
              onClick={() => setExpanded(true)}
              aria-label={`放大 ${title}`}
              aria-haspopup="dialog"
            >
              放大 ↗
            </button>
          )}
        </div>
        {enlarged && legend}
        {children(enlarged)}
      </>
    );
  }

  return (
    <section
      className={`chart-card expandable-chart ${className}`}
      data-metric={metric}
    >
      {content(false)}
      {expanded && (
        <dialog
          ref={dialog}
          className="metric-dialog"
          aria-labelledby={titleId}
          onClose={() => setExpanded(false)}
          onClick={(e) => {
            if (e.target !== e.currentTarget) return;
            const r = e.currentTarget.getBoundingClientRect();
            if (
              e.clientX < r.left ||
              e.clientX > r.right ||
              e.clientY < r.top ||
              e.clientY > r.bottom
            )
              setExpanded(false);
          }}
        >
          {content(true)}
        </dialog>
      )}
    </section>
  );
}
