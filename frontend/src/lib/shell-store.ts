import { create } from "zustand";

/** Things any page can open: stock search and the position size calculator. */
type ShellState = {
  searchOpen: boolean;
  calculatorOpen: boolean;
  setSearchOpen: (open: boolean) => void;
  setCalculatorOpen: (open: boolean) => void;
};

export const useShell = create<ShellState>((set) => ({
  searchOpen: false,
  calculatorOpen: false,
  setSearchOpen: (searchOpen) => set({ searchOpen }),
  setCalculatorOpen: (calculatorOpen) => set({ calculatorOpen }),
}));
