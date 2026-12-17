import { create } from "zustand";
import { createJSONStorage, persist } from "zustand/middleware";

const applyTheme = (theme) => {
  if (typeof document === "undefined") return;
  document.documentElement.classList.toggle("dark", theme === "dark");
};

/** Theme preference. Dark by default; index.html ships with class="dark" so there is no light flash. */
export const useThemeStore = create(
  persist(
    (set, get) => ({
      theme: "dark",
      setTheme: (theme) => {
        applyTheme(theme);
        set({ theme });
      },
      toggleTheme: () => get().setTheme(get().theme === "dark" ? "light" : "dark"),
    }),
    {
      name: "theme-storage",
      storage: createJSONStorage(() => localStorage),
      onRehydrateStorage: () => (state) => applyTheme(state?.theme ?? "dark"),
    },
  ),
);

export default useThemeStore;
