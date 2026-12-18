import { LightningElement } from 'lwc';
export default class BadComp extends LightningElement {
    connectedCallback() {
        eval('1+1');
        this.template.querySelector('div').innerHTML = '<b>hi</b>';
        document.write('x');
        // eval('ignored in comment')
    }
}
