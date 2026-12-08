import React, {
  createContext,
  useCallback,
  useEffect,
  useMemo,
  useState,
} from "react";

type Boxes = Record<string, number[]>;
type Navigation = {
  enabled: boolean;
  boxes: Boxes;
  publish: (grid: string, box: number[]) => void;
};
const emptyBoxes: Boxes = {};
export const NavigationLink = createContext<Navigation | null>(null);

/** Keep native-pixel views outside panels that arm selection may remount. */
export function NavigationProvider({
  scope,
  enabled,
  children,
}: {
  scope: string;
  enabled: boolean;
  children: React.ReactNode;
}) {
  const [state, setState] = useState<{ scope: string; boxes: Boxes }>({
    scope,
    boxes: emptyBoxes,
  });
  const boxes = state.scope === scope ? state.boxes : emptyBoxes;
  useEffect(() => {
    setState((old) =>
      old.scope === scope ? old : { scope, boxes: emptyBoxes },
    );
  }, [scope]);
  const publish = useCallback(
    (grid: string, box: number[]) => {
      if (!box.every(Number.isFinite) || box[2] <= 0 || box[3] <= 0) return;
      setState((old) => {
        const current = old.scope === scope ? old.boxes : emptyBoxes;
        if (current[grid]?.every((value, i) => value === box[i])) return old;
        return { scope, boxes: { ...current, [grid]: [...box] } };
      });
    },
    [scope],
  );
  const value = useMemo(
    () => ({ enabled, boxes, publish }),
    [enabled, boxes, publish],
  );
  return (
    <NavigationLink.Provider value={value}>{children}</NavigationLink.Provider>
  );
}
