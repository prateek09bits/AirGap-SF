trigger AccountTrigger on Account (before insert) {
    for (Account a : Trigger.new) { a.Name = a.Name + '!'; }
    update [SELECT Id FROM Account LIMIT 1];
}
