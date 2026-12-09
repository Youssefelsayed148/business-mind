export const THEME_KEY = "many.theme";

/*
 * Runs in <head> before first paint (see app/layout.tsx) so a dark-mode user never sees a white
 * flash. With no saved choice it follows the operating system setting.
 */
export const themeBootScript = `(function(){try{var t=localStorage.getItem("${THEME_KEY}");var d=t?t==="dark":window.matchMedia("(prefers-color-scheme: dark)").matches;if(d)document.documentElement.classList.add("dark")}catch(e){}})();`;
