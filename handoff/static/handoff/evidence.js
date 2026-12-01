const category = document.querySelector("#id_category")
function showPocFields() {
  for (const name of ["criterion", "expected", "observed", "result"]) {
    const field = document.querySelector(`[data-field="${name}"]`)
    field.hidden = category.value !== "poc"
    field.querySelector("select, textarea").required = !field.hidden
  }
}
category.addEventListener("change", showPocFields)
showPocFields()
