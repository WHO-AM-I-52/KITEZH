/**
 * investmap_update_plan.js — страница плана актуализации Инвесткарты.
 *
 * 1. Фильтр по категориям (вкладки) без перезагрузки.
 * 2. Сортировка таблицы по клику на заголовок без перезагрузки.
 *
 * Работает по data-* атрибутам разметки investmap_data_update_plan.html
 * и partials/_investmap_update_plan_modals.html.
 */
(() => {
  const tabs = document.querySelectorAll("[data-update-category-filter]");
  const recordRows = document.querySelectorAll(
    "[data-update-record-category]"
  );
  const noteRows = document.querySelectorAll(
    "[data-update-note-category]"
  );
  const requestButtons = document.querySelectorAll(
    "[data-category-request-button]"
  );
  const requestForms = document.querySelectorAll(
    "[data-category-request-form]"
  );
  const categoryInputs = document.querySelectorAll(
    "[data-update-category-input]"
  );

  if (!tabs.length) {
    return;
  }

  const setVisible = (rows, categoryId, attributeName) => {
    rows.forEach((row) => {
      const rowCategoryId = row.dataset[attributeName];
      const isVisible =
        categoryId === "all" || rowCategoryId === categoryId;

      row.classList.toggle("d-none", !isVisible);
    });
  };

  const setRequestButtons = (categoryId) => {
    requestButtons.forEach((button) => {
      const isVisible =
        button.dataset.categoryRequestButton === categoryId;

      button.classList.toggle("d-none", !isVisible);
    });
  };

  const applyCategory = (categoryId) => {
    tabs.forEach((item) => {
      const isActive = item.dataset.updateCategoryFilter === categoryId;

      item.classList.toggle("active", isActive);
      item.setAttribute("aria-selected", isActive ? "true" : "false");
    });

    setVisible(recordRows, categoryId, "updateRecordCategory");
    setVisible(noteRows, categoryId, "updateNoteCategory");
    setRequestButtons(categoryId);

    categoryInputs.forEach((input) => {
      input.value = categoryId;
    });
  };

  const rememberCategory = (categoryId) => {
    const url = new URL(window.location.href);

    if (categoryId === "all") {
      url.searchParams.delete("category");
    } else {
      url.searchParams.set("category", categoryId);
    }

    url.hash = "";
    window.history.replaceState(null, "", url);
  };

  requestForms.forEach((form) => {
    form.addEventListener("submit", () => {
      const submitButton = form.querySelector(
        "[data-category-request-submit]"
      );

      if (submitButton) {
        submitButton.disabled = true;
      }
    });
  });

  tabs.forEach((tab) => {
    tab.addEventListener("click", () => {
      const categoryId = tab.dataset.updateCategoryFilter;

      applyCategory(categoryId);
      rememberCategory(categoryId);
    });
  });
})();

(() => {
  const table = document.querySelector("[data-sortable-table]");

  if (!table) {
    return;
  }

  const tbody = table.querySelector("tbody");
  const headers = table.querySelectorAll("th[data-sort-key]");
  const collator = new Intl.Collator("ru", {
    numeric: true,
    sensitivity: "base",
  });
  const groups = [];
  let currentGroup = null;

  Array.from(tbody.children).forEach((row) => {
    if (row.hasAttribute("data-update-record-category")) {
      currentGroup = {
        index: groups.length,
        main: row,
        rows: [row],
      };
      groups.push(currentGroup);
    } else if (currentGroup) {
      currentGroup.rows.push(row);
    }
  });

  let sortKey = null;
  let sortKind = "text";
  let sortDirection = 0;

  const datasetName = (key) =>
    "sort" + key.charAt(0).toUpperCase() + key.slice(1);

  const compareGroups = (a, b) => {
    const name = datasetName(sortKey);
    const aValue = a.main.dataset[name] || "";
    const bValue = b.main.dataset[name] || "";

    if (aValue === "" && bValue === "") {
      return a.index - b.index;
    }
    if (aValue === "") {
      return 1;
    }
    if (bValue === "") {
      return -1;
    }

    const result =
      sortKind === "number"
        ? Number(aValue) - Number(bValue)
        : collator.compare(aValue, bValue);

    return result !== 0 ? result * sortDirection : a.index - b.index;
  };

  const render = () => {
    const ordered = groups.slice();

    if (sortDirection === 0) {
      ordered.sort((a, b) => a.index - b.index);
    } else {
      ordered.sort(compareGroups);
    }

    ordered.forEach((group) => {
      group.rows.forEach((row) => tbody.appendChild(row));
    });

    headers.forEach((header) => {
      const isActive =
        sortDirection !== 0 && header.dataset.sortKey === sortKey;
      const indicator = header.querySelector(".sort-indicator");

      if (indicator) {
        indicator.textContent = isActive
          ? (sortDirection === 1 ? "\u25B2" : "\u25BC")
          : "";
      }

      header.setAttribute(
        "aria-sort",
        isActive
          ? (sortDirection === 1 ? "ascending" : "descending")
          : "none"
      );
    });
  };

  const toggleSort = (header) => {
    const key = header.dataset.sortKey;

    if (sortKey !== key) {
      sortKey = key;
      sortKind = header.dataset.sortKind || "text";
      sortDirection = 1;
    } else if (sortDirection === 1) {
      sortDirection = -1;
    } else {
      sortKey = null;
      sortDirection = 0;
    }

    render();
  };

  headers.forEach((header) => {
    header.addEventListener("click", () => toggleSort(header));
    header.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        toggleSort(header);
      }
    });
  });
})();
