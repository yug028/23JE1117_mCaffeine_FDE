// Add/remove line-item rows. Convenience only; all checks run on the server.
(function () {
  const body = document.querySelector("#lines tbody");
  const tpl = document.getElementById("line-tpl");
  const renumber = () => body.querySelectorAll("tr").forEach((tr, i) => (tr.querySelector(".idx").textContent = i + 1));
  document.getElementById("add-line").addEventListener("click", () => {
    body.appendChild(tpl.content.cloneNode(true));
    renumber();
  });
  body.addEventListener("click", (e) => {
    if (e.target.classList.contains("remove")) {
      e.target.closest("tr").remove();
      renumber();
    }
  });
})();
