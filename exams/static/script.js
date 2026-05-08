const uploadBox = document.getElementById("uploadBox");
const fileInput = document.getElementById("pdfInput");
const loading = document.getElementById("loading");
const btn = document.getElementById("analyzeBtn");

uploadBox.addEventListener("click", () => fileInput.click());

fileInput.addEventListener("change", () => {
    uploadBox.style.background = "rgba(112,161,255,.15)";
});

document.getElementById("uploadForm").addEventListener("submit", () => {
    btn.disabled = true;
    btn.innerText = "⏳ جاري التحليل...";
    loading.classList.remove("hidden");
});
