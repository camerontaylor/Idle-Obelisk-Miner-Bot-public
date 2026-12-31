/* ============================================================
   dashboard-sheet.js: open and close a bottom sheet
   ============================================================
   A sheet is a native <dialog class="sheet" aria-labelledby="...">: the browser
   keeps the focus inside, closes it on Escape and gives the focus back.

     <dialog class="sheet" id="x" aria-labelledby="x-title">
       <h2 id="x-title">...</h2><div class="sheet-body">...</div>
       <div class="sheet-foot"><button class="btn quiet" data-sheet-close>Cancel</button>
         <button class="btn primary">Save</button></div></dialog>

   openSheet(dialog) shows it, closeSheet(dialog) closes it, and any
   [data-sheet-close] inside closes it too. Listen for the dialog's own "close"
   event to drop a draft: it fires however the sheet was closed.
*/

function _besideSheet(dialog, event){
  const box = dialog.getBoundingClientRect();
  return event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom;
}

function openSheet(dialog){
  if(!dialog.sheetReady){
    dialog.sheetReady = true;
    /* The backdrop and the padding both report the dialog as the target, so the
       position decides. Both ends of the press must be beside the sheet: a text
       selection that ends outside must not close it. */
    let pressedBeside = false;
    dialog.addEventListener('pointerdown', event => { pressedBeside = event.target === dialog && _besideSheet(dialog, event); });
    dialog.addEventListener('click', event => {
      const beside = pressedBeside && event.target === dialog && _besideSheet(dialog, event);
      pressedBeside = false;
      if(beside || event.target.closest('[data-sheet-close]')) closeSheet(dialog);
    });
  }
  if(!dialog.open) dialog.showModal();
}

function closeSheet(dialog){
  if(dialog.open) dialog.close();
}
