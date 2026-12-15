document.addEventListener('DOMContentLoaded', () => {
    const excursionSelect = document.getElementById('excursionSelect');
    const seatsInput = document.getElementById('seatsCount');
    const dateDisplay = document.getElementById('excursionDateTime');
    const totalDisplay = document.getElementById('totalPriceDisplay');

    function updateBookingSummary() {
        if (!excursionSelect) return;
        const selected = excursionSelect.options[excursionSelect.selectedIndex];
        if (!selected) return;
        const price = parseFloat(selected.dataset.price || 0);
        const dateTime = selected.dataset.datetime || '';
        const seats = Math.max(1, parseInt(seatsInput ? seatsInput.value : 1, 10) || 1);

        if (dateDisplay) {
            dateDisplay.value = dateTime;
        }
        if (totalDisplay) {
            const total = price * seats;
            totalDisplay.textContent = `${total.toLocaleString('ru-RU')} ₽`;
        }
    }

    if (excursionSelect) {
        excursionSelect.addEventListener('change', updateBookingSummary);
        if (seatsInput) {
            seatsInput.addEventListener('input', updateBookingSummary);
        }
        updateBookingSummary();
    }
});
