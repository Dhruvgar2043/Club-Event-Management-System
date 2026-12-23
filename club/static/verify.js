// Keep the one-time key out of HTTP request URLs and server access logs.
const field = document.querySelector('input[name="key"]');
field.value = window.location.hash.slice(1);
history.replaceState(null, "", "/verify");
