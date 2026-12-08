// The page loader plays once per browser tab. On later pages this runs before
// anything is drawn and hides it, so there is no flash. Loaded without defer
// on purpose, from <head>.
try {
  if (sessionStorage.getItem("loader-seen")) document.documentElement.classList.add("loader-seen");
  else sessionStorage.setItem("loader-seen", "1");
} catch (e) {
  /* storage blocked (private mode etc.): the loader just plays as normal */
}
