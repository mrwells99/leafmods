//switch between register and login
const authBox = document.querySelector('.auth-box1')
const authWrapper = document.querySelector('.auth-wrapper')
const switchButtonContainer = document.querySelector('.switch')
const switchButton = document.querySelector('.switch-button')
const arrowImg = document.querySelector('.right-arrow')
let side = 'login'

function loginSide() {
    //removing then adding classes

    authWrapper.classList.remove('borderOff_transformPageLeft')
    authBox.classList.remove('borderOff_transformAuthBoxLeft')
    switchButtonContainer.classList.remove('switch-button-animationLeft')

    authWrapper.classList.add('borderOff_transformPageRight')
    authBox.classList.add('borderOff_transformAuthBoxRight')
    switchButtonContainer.classList.add('switch-button-animationRight')
}

function registerSide() {
    //same dealio
    
    authWrapper.classList.remove('borderOff_transformPageRight')
    authBox.classList.remove('borderOff_transformAuthBoxRight')
    switchButtonContainer.classList.remove('switch-button-animationRight')


    authWrapper.classList.add('borderOff_transformPageLeft')
    authBox.classList.add('borderOff_transformAuthBoxLeft')
    switchButtonContainer.classList.add('switch-button-animationLeft')
}

switchButton.addEventListener('click', () => {
    switchButton.classList.add('switchBegin')
    switchButton.disabled = true
    if (side === 'login') {
        loginSide()

        //switching variable
        side = 'register'
        setTimeout(() => {
            arrowImg.src = '/static/img/4-arrows-right-flipped.png'
        },220)
    } else {
        registerSide()

        //reseting variable
        side = 'login'
        setTimeout(() => {
            arrowImg.src = '/static/img/4-arrows-right.png'
        },220)
    }
    setTimeout(() => {
        switchButton.classList.remove('switchBegin')
        switchButton.disabled = false
    },601)
})