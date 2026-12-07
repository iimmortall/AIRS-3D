for (const switcher of document.querySelectorAll("[data-switcher]")) {
  const list = switcher.querySelector("[data-switcher-controls]");
  const tabs = Array.from(list.querySelectorAll("button"));
  const panels = tabs.map((tab) => document.getElementById(tab.getAttribute("aria-controls")));

  function selectTab(index, focus = false) {
    tabs.forEach((tab, position) => {
      const selected = position === index;
      tab.setAttribute("aria-selected", String(selected));
      tab.tabIndex = selected ? 0 : -1;
      panels[position].hidden = !selected;
    });
    if (focus) tabs[index].focus();
  }

  list.setAttribute("role", "tablist");
  list.setAttribute("aria-label", "Scene demos");
  tabs.forEach((tab, index) => {
    tab.setAttribute("role", "tab");
    panels[index].setAttribute("role", "tabpanel");
    panels[index].setAttribute("aria-labelledby", tab.id);
    panels[index].tabIndex = 0;
    tab.addEventListener("click", () => selectTab(index));
    tab.addEventListener("keydown", (event) => {
      let destination;
      switch (event.key) {
        case "ArrowRight": destination = (index + 1) % tabs.length; break;
        case "ArrowLeft": destination = (index - 1 + tabs.length) % tabs.length; break;
        case "Home": destination = 0; break;
        case "End": destination = tabs.length - 1; break;
        default: return;
      }
      event.preventDefault();
      selectTab(destination, true);
    });
  });
  selectTab(0);
  list.hidden = false;
}

const copyBibtex = document.getElementById("copy-bibtex");
if (copyBibtex && navigator.clipboard?.writeText) {
  const citation = document.getElementById("project-bibtex");
  const status = document.getElementById("citation-status");
  copyBibtex.hidden = false;
  copyBibtex.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(citation.textContent);
      status.textContent = "BibTeX copied.";
    } catch {
      status.textContent = "Select the BibTeX above to copy it.";
    }
  });
}
