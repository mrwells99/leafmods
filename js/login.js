//switch between register and login
const authBox = document.querySelector('.auth-box1')
const authWrapper = document.querySelector('.auth-wrapper')
let side = 

document.querySelector(".switch-button").addEventListener('click', function() {
    this.classList.toggle('activated')
    authWrapper.classList.add('borderOff_transformPage')
})