"use strict";

/**
 * MoneyTrack - Main JavaScript
 */

document.addEventListener("DOMContentLoaded", () => {
    initializeFlashMessages();
    initializeCategoryFilter();
    initializeSourceAllocation();
});


/**
 * FLASH MESSAGES
 */
function initializeFlashMessages() {
    const messages = document.querySelectorAll(".flash-message");

    messages.forEach((message) => {
        window.setTimeout(() => {
            message.classList.add("flash-hidden");

            window.setTimeout(() => {
                message.remove();
            }, 300);
        }, 4000);
    });
}


/**
 * CATEGORY FILTER
 * Menampilkan kategori sesuai jenis transaksi.
 */
function initializeCategoryFilter() {
    const typeSelect = document.getElementById("type");
    const categorySelect = document.getElementById("category_id");

    // Berhenti jika halaman tidak memiliki form transaksi.
    if (!typeSelect || !categorySelect) return;

    function filterCategories() {
        const selectedType = typeSelect.value;

        let firstAvailable = null;
        let selectedIsValid = false;

        Array.from(categorySelect.options).forEach((option) => {
            const isAvailable = option.dataset.type === selectedType;

            option.hidden = !isAvailable;
            option.disabled = !isAvailable;

            if (isAvailable && firstAvailable === null) {
                firstAvailable = option;
            }

            if (isAvailable && option.selected) {
                selectedIsValid = true;
            }
        });

        if (!selectedIsValid && firstAvailable) {
            firstAvailable.selected = true;
        }
    }

    typeSelect.addEventListener("change", filterCategories);

    filterCategories();
}


/**
 * SMART SOURCE ALLOCATION
 * Mengatur pembagian nominal transaksi
 * ke satu atau beberapa sumber uang.
 */
function initializeSourceAllocation() {
    const allocationList = document.getElementById("allocation-list");
    const addAllocationButton = document.getElementById("add-allocation");
    const amountInput = document.getElementById("amount");

    const transactionTotal = document.getElementById("transaction-total");
    const allocationTotal = document.getElementById("allocation-total");
    const allocationStatus = document.getElementById("allocation-status");

    // Berhenti jika halaman bukan halaman transaksi.
    if (
        !allocationList ||
        !addAllocationButton ||
        !amountInput ||
        !transactionTotal ||
        !allocationTotal ||
        !allocationStatus
    ) return;

    function formatRupiah(value) {
        return "Rp " + Number(value || 0).toLocaleString("id-ID");
    }

    function getRows() {
        return allocationList.querySelectorAll(".allocation-row");
    }

    function updateAllocationUI() {
        const rows = getRows();
        const isMultiple = rows.length > 1;

        rows.forEach((row) => {
            const input = row.querySelector(
                'input[name="allocation_amount[]"]'
            );

            const removeButton = row.querySelector(".remove-allocation");

            if (!input || !removeButton) return;

            input.style.display = isMultiple ? "" : "none";
            removeButton.disabled = !isMultiple;

            // Jika hanya satu sumber, nominal otomatis mengikuti transaksi.
            if (!isMultiple) {
                input.value = amountInput.value;
            }
        });

        updateAllocationSummary();
    }

    function updateAllocationSummary() {
        const total = Number(amountInput.value || 0);
        const rows = getRows();

        let allocated = 0;

        rows.forEach((row) => {
            const input = row.querySelector(
                'input[name="allocation_amount[]"]'
            );

            if (input) {
                allocated += Number(input.value || 0);
            }
        });

        transactionTotal.textContent = formatRupiah(total);
        allocationTotal.textContent = formatRupiah(allocated);

        if (total <= 0) {
            allocationStatus.textContent = "Masukkan nominal transaksi.";
            allocationStatus.className = "";
        } else if (Math.abs(total - allocated) < 0.001) {
            allocationStatus.textContent = "Pembagian nominal sudah sesuai.";
            allocationStatus.className = "allocation-valid";
        } else {
            allocationStatus.textContent =
                "Selisih: " + formatRupiah(total - allocated);

            allocationStatus.className = "allocation-invalid";
        }
    }

    // Menambahkan sumber uang.
    addAllocationButton.addEventListener("click", () => {
        const firstRow = allocationList.querySelector(".allocation-row");

        if (!firstRow) return;

        const newRow = firstRow.cloneNode(true);

        const newInput = newRow.querySelector(
            'input[name="allocation_amount[]"]'
        );

        newInput.value = "";

        const usedSources = Array.from(
            allocationList.querySelectorAll(
                'select[name="allocation_source_id[]"]'
            )
        ).map((select) => select.value);

        const newSelect = newRow.querySelector("select");

        const availableOption = Array.from(newSelect.options).find(
            (option) => !usedSources.includes(option.value)
        );

        if (!availableOption) {
            alert("Semua sumber uang sudah dipilih.");
            return;
        }

        newSelect.value = availableOption.value;

        allocationList.appendChild(newRow);

        updateAllocationUI();
    });

    // Menghapus sumber uang.
    allocationList.addEventListener("click", (event) => {
        if (event.target.classList.contains("remove-allocation")) {
            if (getRows().length > 1) {
                event.target.closest(".allocation-row").remove();
                updateAllocationUI();
            }
        }
    });

    // Memperbarui nominal ketika total transaksi berubah.
    amountInput.addEventListener("input", () => {
        updateAllocationUI();
    });

    // Memperbarui ringkasan ketika nominal alokasi berubah.
    allocationList.addEventListener("input", (event) => {
        if (event.target.name === "allocation_amount[]") {
            updateAllocationSummary();
        }
    });

    updateAllocationUI();
}
