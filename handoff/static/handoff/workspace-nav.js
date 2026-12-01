// Native details keeps the destinations available without JavaScript.
const workspaceMenu = document.querySelector(".workspace-menu")
const compactLayout = window.matchMedia("(max-width: 820px)")

function fitWorkspaceNavigation() {
  workspaceMenu.open = !compactLayout.matches || workspaceMenu.hasAttribute("data-workspace-index")
}
fitWorkspaceNavigation()
compactLayout.addEventListener("change", fitWorkspaceNavigation)
