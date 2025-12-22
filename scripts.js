// scripts.js

// Function to handle event registration
function registerForEvent(eventName) {
    alert(`You have successfully registered for ${eventName}!`);
}

// Handle membership form submission
document.getElementById('membershipForm').addEventListener('submit', function (e) {
    e.preventDefault();
    
    const name = document.getElementById('name').value;
    const email = document.getElementById('email').value;
    
    alert(`Thank you for joining, ${name}! We will send a confirmation email to ${email}.`);
});
