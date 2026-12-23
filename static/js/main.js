// BillBuddy small page scripts.
document.addEventListener("DOMContentLoaded", function () {
    var radios = document.querySelectorAll('input[name="share_mode"]');
    var pickGroup = document.getElementById("share-pick-group");
    if (!radios.length || !pickGroup) {
        return;
    }

    function updateSharePick() {
        var selected = document.querySelector('input[name="share_mode"]:checked');
        var show = selected && selected.value === "selected";
        pickGroup.style.display = show ? "" : "none";
        pickGroup.querySelectorAll('input[type="checkbox"]').forEach(function (box) {
            box.disabled = !show;
        });
    }

    radios.forEach(function (radio) {
        radio.addEventListener("change", updateSharePick);
    });
    updateSharePick();
});
