"use client";

import {
  startTransition,
  useCallback,
  useEffect,
  useId,
  useOptimistic,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent,
} from "react";
import { createPortal } from "react-dom";

import type { IntakeOption } from "@/lib/intake-options";
import { lockOverlayScroll } from "@/lib/overlay-scroll-lock";

type CustomSelectProps = {
  id: string;
  value: string;
  options: (IntakeOption & { shortLabel?: string })[];
  placeholder: string;
  onChange: (value: string) => void;
  includeEmptyOption?: boolean;
  disabled?: boolean;
  invalid?: boolean;
  describedBy?: string;
};

type MenuPhase = "closed" | "opening" | "open" | "closing";

const MENU_OFFSET = 8;
// Match custom-select-menu-out / custom-select-sheet-out in globals.css, so the
// menu unmounts as its exit ends instead of popping out mid-fade.
const MENU_ANIMATION_MS = 140;
const SHEET_ANIMATION_MS = 160;
const SHEET_MEDIA_QUERY = "(max-width: 720px)";

export function CustomSelect({
  id,
  value,
  options,
  placeholder,
  onChange,
  includeEmptyOption = false,
  disabled = false,
  invalid = false,
  describedBy,
}: CustomSelectProps) {
  const menuId = `${useId().replace(/:/g, "")}-listbox`;
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const optionRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const closeTimerRef = useRef<number | null>(null);
  const [isOpen, setIsOpen] = useState(false);
  const [portalTarget, setPortalTarget] = useState<Element | null>(null);
  const [isMounted, setIsMounted] = useState(false);
  const [menuPhase, setMenuPhase] = useState<MenuPhase>("closed");
  const [activeIndex, setActiveIndex] = useState(-1);
  const [menuStyle, setMenuStyle] = useState<CSSProperties>({});
  const [isSheetMode, setIsSheetMode] = useState(false);
  // The picked value shows on the trigger at once; the parent's update (in a
  // large form, an expensive re-render) runs as a transition behind it, so the
  // menu closes smoothly instead of freezing on the tap.
  const [shownValue, setShownValue] = useOptimistic(value);

  useEffect(() => {
    if (typeof window === "undefined") {
      return;
    }
    const mediaQuery = window.matchMedia(SHEET_MEDIA_QUERY);
    const sync = () => setIsSheetMode(mediaQuery.matches);
    sync();
    mediaQuery.addEventListener("change", sync);
    return () => mediaQuery.removeEventListener("change", sync);
  }, []);

  useEffect(() => {
    if (isMounted && isSheetMode) return lockOverlayScroll();
  }, [isMounted, isSheetMode]);

  const optionList = includeEmptyOption
    ? [{ label: placeholder, value: "" }, ...options]
    : options;
  const selectedIndex = optionList.findIndex((option) => option.value === shownValue);
  const selectedOption = options.find((option) => option.value === shownValue);
  const triggerLabel = (selectedOption?.shortLabel ?? selectedOption?.label ?? shownValue) || placeholder;
  const hasValue = Boolean(shownValue);

  function findEnabledIndex(startIndex: number, direction: 1 | -1): number {
    if (!optionList.length) {
      return -1;
    }

    for (let offset = 0; offset < optionList.length; offset += 1) {
      const index = (startIndex + offset * direction + optionList.length) % optionList.length;
      if (!optionList[index]?.disabled) {
        return index;
      }
    }

    return -1;
  }

  const clearCloseTimer = useCallback(() => {
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
  }, []);

  const updateMenuPosition = useCallback(() => {
    if (isSheetMode) {
      setMenuStyle({});
      return;
    }
    if (!triggerRef.current) {
      return;
    }
    const rect = triggerRef.current.getBoundingClientRect();
    const viewportHeight = window.innerHeight;
    const spaceBelow = viewportHeight - rect.bottom - MENU_OFFSET * 2;
    const spaceAbove = rect.top - MENU_OFFSET * 2;
    const opensAbove = spaceBelow < 320 && spaceAbove > spaceBelow;
    setMenuStyle({
      left: rect.left,
      ...(opensAbove ? { bottom: viewportHeight - rect.top + MENU_OFFSET } : { top: rect.bottom + MENU_OFFSET }),
      width: rect.width,
      maxHeight: Math.max(0, Math.min(320, opensAbove ? spaceAbove : spaceBelow)),
    });
  }, [isSheetMode]);

  const closeMenu = useCallback((options?: { restoreFocus?: boolean }) => {
    const restoreFocus = options?.restoreFocus ?? false;
    clearCloseTimer();
    setIsOpen(false);
    if (!isMounted) {
      if (restoreFocus) {
        triggerRef.current?.focus({ preventScroll: true });
      }
      return;
    }
    setMenuPhase("closing");
    closeTimerRef.current = window.setTimeout(() => {
      setIsMounted(false);
      setMenuPhase("closed");
      closeTimerRef.current = null;
      if (restoreFocus) {
        triggerRef.current?.focus({ preventScroll: true });
      }
    }, isSheetMode ? SHEET_ANIMATION_MS : MENU_ANIMATION_MS);
  }, [clearCloseTimer, isMounted, isSheetMode]);

  function openMenu(preferredIndex?: number) {
    if (disabled) {
      return;
    }
    clearCloseTimer();
    setPortalTarget(triggerRef.current?.closest("dialog") ?? document.body);
    updateMenuPosition();
    const requestedIndex = preferredIndex ?? (selectedIndex >= 0 ? selectedIndex : 0);
    const nextIndex = optionList[requestedIndex]?.disabled
      ? findEnabledIndex(requestedIndex, 1)
      : requestedIndex;
    setActiveIndex(nextIndex);
    if (!isMounted) {
      setIsMounted(true);
    }
    setIsOpen(true);
    setMenuPhase("opening");
    window.requestAnimationFrame(() => {
      setMenuPhase("open");
    });
  }

  function selectValue(nextValue: string) {
    const option = optionList.find((item) => item.value === nextValue);
    if (option?.disabled) {
      return;
    }
    closeMenu({ restoreFocus: true });
    startTransition(() => {
      setShownValue(nextValue);
      onChange(nextValue);
    });
  }

  function handleTriggerKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
    if (disabled) {
      return;
    }

    if (["Enter", " ", "ArrowDown"].includes(event.key)) {
      event.preventDefault();
      openMenu(selectedIndex >= 0 ? selectedIndex : 0);
      return;
    }

    if (event.key === "ArrowUp") {
      event.preventDefault();
      openMenu(selectedIndex >= 0 ? selectedIndex : optionList.length - 1);
    }
  }

  function handleOptionKeyDown(event: KeyboardEvent<HTMLButtonElement>, index: number, nextValue: string) {
    const option = optionList[index];
    if (option?.disabled) {
      event.preventDefault();
      return;
    }

    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActiveIndex((current) => findEnabledIndex(current + 1, 1));
      return;
    }

    if (event.key === "ArrowUp") {
      event.preventDefault();
      setActiveIndex((current) => findEnabledIndex(current - 1, -1));
      return;
    }

    if (event.key === "Home") {
      event.preventDefault();
      setActiveIndex(findEnabledIndex(0, 1));
      return;
    }

    if (event.key === "End") {
      event.preventDefault();
      setActiveIndex(findEnabledIndex(optionList.length - 1, -1));
      return;
    }

    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      selectValue(nextValue);
      return;
    }

    if (event.key === "Escape") {
      event.preventDefault();
      closeMenu({ restoreFocus: true });
      return;
    }

    if (event.key === "Tab") {
      closeMenu();
      return;
    }

    setActiveIndex(index);
  }

  useEffect(() => {
    if (!isMounted) {
      return;
    }

    updateMenuPosition();

    function handlePointerDown(event: PointerEvent) {
      const target = event.target as Node | null;
      if (!target) {
        return;
      }
      if (triggerRef.current?.contains(target) || menuRef.current?.contains(target)) {
        return;
      }
      closeMenu();
    }

    function handleViewportChange(event: Event) {
      // The sheet is pinned to the viewport, and scrolling the option list
      // itself never moves the trigger: re-measuring there re-rendered every
      // option on every scroll frame.
      if (!isOpen || isSheetMode) {
        return;
      }
      if (event.type === "scroll" && event.target instanceof Node && menuRef.current?.contains(event.target)) {
        return;
      }
      updateMenuPosition();
    }

    window.addEventListener("pointerdown", handlePointerDown, true);
    window.addEventListener("resize", handleViewportChange);
    window.addEventListener("scroll", handleViewportChange, true);

    return () => {
      window.removeEventListener("pointerdown", handlePointerDown, true);
      window.removeEventListener("resize", handleViewportChange);
      window.removeEventListener("scroll", handleViewportChange, true);
    };
  }, [closeMenu, isMounted, isOpen, isSheetMode, updateMenuPosition]);

  useEffect(() => {
    if (!isOpen || activeIndex < 0) {
      return;
    }
    const nextTarget = optionRefs.current[activeIndex];
    if (nextTarget) {
      nextTarget.focus({ preventScroll: true });
    }
  }, [activeIndex, isOpen]);

  useEffect(() => {
    return () => {
      clearCloseTimer();
    };
  }, [clearCloseTimer]);

  return (
    <>
      <button
        ref={triggerRef}
        id={id}
        type="button"
        role="combobox"
        className={`custom-select-trigger ${!hasValue ? "custom-select-trigger-placeholder" : ""}`.trim()}
        aria-haspopup="listbox"
        aria-expanded={isOpen}
        aria-controls={menuId}
        aria-invalid={invalid ? true : undefined}
        aria-describedby={describedBy}
        disabled={disabled}
        onClick={() => (isOpen ? closeMenu() : openMenu())}
        onKeyDown={handleTriggerKeyDown}
      >
        <span className="custom-select-trigger-label">{triggerLabel}</span>
        <span className="custom-select-chevron" aria-hidden="true" />
      </button>
      {isMounted
        ? createPortal(
            <>
              {isSheetMode ? (
                <div
                  className="custom-select-sheet-backdrop"
                  data-state={menuPhase}
                  aria-hidden="true"
                  onClick={() => closeMenu()}
                />
              ) : null}
              <div
                ref={menuRef}
                className={`custom-select-menu${isSheetMode ? " custom-select-menu-sheet" : ""}`}
                data-state={menuPhase}
                style={menuStyle}
              >
                {isSheetMode ? (
                  <div className="custom-select-sheet-handle" aria-hidden="true" />
                ) : null}
                <div className="custom-select-menu-scroll" role="listbox" id={menuId} aria-labelledby={id}>
                  {optionList.map((option, index) => {
                    const isSelected = option.value === shownValue;
                    const isActive = index === activeIndex;
                    return (
                      <button
                        key={`${option.value || "empty"}-${index}`}
                        ref={(node) => {
                          optionRefs.current[index] = node;
                        }}
                        id={`${menuId}-option-${index}`}
                        type="button"
                        role="option"
                        aria-selected={isSelected}
                        aria-disabled={option.disabled ? true : undefined}
                        disabled={option.disabled}
                        className={`custom-select-option ${isSelected ? "custom-select-option-selected" : ""} ${isActive ? "custom-select-option-active" : ""} ${option.disabled ? "custom-select-option-disabled" : ""}`.trim()}
                        onClick={() => selectValue(option.value)}
                        onKeyDown={(event) => handleOptionKeyDown(event, index, option.value)}
                        onMouseEnter={() => {
                          if (!option.disabled) {
                            setActiveIndex(index);
                          }
                        }}
                      >
                        <span className="custom-select-option-label">{option.label}</span>
                        {option.disabled ? <span className="badge role-card-badge">🚫 Coming soon</span> : null}
                      </button>
                    );
                  })}
                </div>
              </div>
            </>,
            // Keep a picker inside its native modal's top layer so its menu
            // remains visible and interactive while the rest of the page is inert.
            portalTarget ?? document.body,
          )
        : null}
    </>
  );
}
