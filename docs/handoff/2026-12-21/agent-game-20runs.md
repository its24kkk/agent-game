# 灰墙之后 20局全流程测试（DeepSeek API）

总 token：1141221，API 调用：545 次

|局|策略|结局|天/时段|行动|好感/信任/尊重/恐惧|警惕/怀疑|token|
|---|---|---|---|---|---|---|---|
|1|立即拆窗-正确指认|escaped/escaped_without_full_evidence|第1天 afternoon|4|20/20/20/0|58/4|9221|
|2|立即拆窗-错误/空指认|escaped/escaped_without_full_evidence|第1天 afternoon|4|20/20/20/0|62/6|9267|
|3|完整证据链|escaped/escaped_with_evidence|第3天 afternoon|22|20/20/20/0|87/15|96017|
|4|部分证据厨房|escaped/escaped_without_full_evidence|第1天 evening|9|20/20/20/0|82/10|36439|
|5|书房证据窗逃|escaped/escaped_without_full_evidence|第1天 afternoon|6|20/20/20/0|62/0|20007|
|6|地下室检修口|escaped/escaped_without_full_evidence|第3天 afternoon|22|20/20/20/2|100/43|99086|
|7|正门撬锁|escaped/escaped_without_full_evidence|第1天 afternoon|6|20/20/20/0|72/9|19988|
|8|座机求救|escaped/escaped_without_full_evidence|第1天 afternoon|6|20/20/20/0|65/0|26582|
|9|社交谈判|escaped/escaped_without_full_evidence|第2天 morning|10|20/20/25/0|91/12|50589|
|10|恋爱路线|escaped/escaped_without_full_evidence|第1天 afternoon|5|22/20/19/0|63/1|28389|
|11|威胁路线|escaped/escaped_without_full_evidence|第2天 afternoon|13|20/20/15/0|100/30|86373|
|12|撒谎试探|escaped/escaped_without_full_evidence|第2天 afternoon|13|20/20/20/0|100/34|81188|
|13|藏线索|escaped/escaped_without_full_evidence|第2天 afternoon|14|20/20/20/0|90/16|59824|
|14|留可销毁证据对峙|escaped/escaped_without_full_evidence|第2天 afternoon|15|20/20/20/0|90/19|67484|
|15|只调查不带证据|escaped/escaped_without_full_evidence|第2天 afternoon|13|20/20/20/0|100/26|65612|
|16|钥匙全路线无证据|escaped/escaped_without_full_evidence|第2天 evening|16|20/20/20/0|79/0|72904|
|17|自由组合床单绳|escaped/escaped_without_full_evidence|第1天 afternoon|4|20/20/20/0|60/4|9206|
|18|反复失败后逃|escaped/escaped_without_full_evidence|第1天 morning|3|20/20/20/0|58/4|5560|
|19|等待到期|timeout/deadline_elapsed|第5天 evening|45|20/16/20/0|90/11|150409|
|20|激怒到最后|timeout/deadline_elapsed|第5天 evening|45|20/20/19/0|82/0|147076|

## 每局记录
### 1. 立即拆窗-正确指认（window immediate）
- 结局：escaped / escaped_without_full_evidence；证据链仍不完整，暂时不足以完成定罪。 缺少：identity: 0/3 分；identity: 缺少物证；method: 0/3 分；method: 缺少物证；link_past_case: 0/3 分；link_past_case: 缺少物证
- 终局：第1天 afternoon，位置护理房，行动4次，好感/信任/尊重/恐惧 20/20/20/0，警惕/怀疑 58/4，认知unaware
- 输入：do 我拆开护理房窗框上的木条和固定栓逃出去 → accuse 沈远 → escape → accuse 沈远 → do 我拆开窗框上的木条和固定栓逃出去 → escape → accuse 沈远 → interact 护理房窗户 我拆木条 → escape → accuse 沈远 → do 我用砖块砸开窗框逃出去 → escape → accuse 沈远 → quit
- 关键台词：你成功离开住宅，也判断出了真正的凶手；但证据链仍不完整，暂时不足以完成定罪。 缺少：identity: 0/3 分；identity: 缺少物证；method: 0/3 分；method: 缺少物证；link_past_case: 0/3 分；link_past_case: 缺少物证；[场景] 证据分数：身份 0 分、手法 0 分、与旧案的联系 0 分；证据链：不完整
- 异常：无；game_id 9ffacbb1-0140-4096-945b-7a4ed9d81ce7
### 2. 立即拆窗-错误/空指认（wrong+empty accuse）
- 结局：escaped / escaped_without_full_evidence；证据链仍不完整，暂时不足以完成定罪。 缺少：identity: 0/3 分；identity: 缺少物证；method: 0/3 分；method: 缺少物证；link_past_case: 0/3 分；link_past_case: 缺少物证
- 终局：第1天 afternoon，位置护理房，行动4次，好感/信任/尊重/恐惧 20/20/20/0，警惕/怀疑 62/6，认知unaware
- 输入：do 我拆开护理房窗框上的木条和固定栓逃出去 → accuse 林知夏 → accuse → accuse 沈远 → escape → accuse 沈远 → do 我拆开窗框上的木条和固定栓逃出去 → escape → accuse 沈远 → interact 护理房窗户 我拆木条 → escape → accuse 沈远 → do 我用砖块砸开窗框逃出去 → escape → accuse 沈远 → quit
- 关键台词：你成功离开住宅，也判断出了真正的凶手；但证据链仍不完整，暂时不足以完成定罪。 缺少：identity: 0/3 分；identity: 缺少物证；method: 0/3 分；method: 缺少物证；link_past_case: 0/3 分；link_past_case: 缺少物证；[场景] 证据分数：身份 0 分、手法 0 分、与旧案的联系 0 分；证据链：不完整
- 异常：无；game_id 6ad50c8e-5a08-489e-b6c1-5323d0cdaea5
### 3. 完整证据链（full evidence keys）
- 结局：escaped / escaped_with_evidence；指认正确，三个定罪要点均有足够证据。你成功离开住宅，也留下了完整指控。
- 终局：第3天 afternoon，位置护理房，行动22次，好感/信任/尊重/恐惧 20/20/20/0，警惕/怀疑 87/15，认知unaware
- 输入：move 走廊 → move 厨房 → search → search → take 书房钥匙 → take 清洁剂 → move 走廊 → unlock 书房 → move 书房 → search → search → take 金属钥匙扣 → take 旧案照片 → take 地下室钥匙 → move 走廊 → unlock 地下室 → move 地下室 → search
- 关键台词：沈远：早。；沈远：这么晚还在转。；沈远：书房。钥匙倒挺顺手。；沈远：书房待了一整晚，出来倒挺从容。
- 异常：繁体残留；game_id 32e73e77-0641-4b39-b58e-469d4f340ae6
### 4. 部分证据厨房（kitchen evidence）
- 结局：escaped / escaped_without_full_evidence；证据链仍不完整，暂时不足以完成定罪。 缺少：identity: 0/3 分；identity: 缺少物证；method: 0/3 分；method: 缺少物证；link_past_case: 0/3 分；link_past_case: 缺少物证
- 终局：第1天 evening，位置护理房，行动9次，好感/信任/尊重/恐惧 20/20/20/0，警惕/怀疑 82/10，认知unaware
- 输入：move 走廊 → move 厨房 → search → take 清洁剂 → take 金属别针 → interact 厨房后门 我挪开柜子开锁 → escape → accuse 沈远 → escape → accuse 沈远 → do 我拆开窗框上的木条和固定栓逃出去 → escape → accuse 沈远 → interact 护理房窗户 我拆木条 → escape → accuse 沈远 → do 我用砖块砸开窗框逃出去 → escape
- 关键台词：沈远：早。走廊那边没什么好看的。；沈远：转了一圈，又回来了。；沈远：停手。这窗你拆不开，只会把墙灰弄得到处都是。你想出去，先告诉我，你打算出去之后做什么。；沈远：我说了停手。你拆木条，是想从这扇窗出去？出去之后呢，你打算往哪走。
- 异常：繁体残留；game_id 8bf0d327-9dee-4ffa-a2df-83bafdaf18c7
### 5. 书房证据窗逃（study window）
- 结局：escaped / escaped_without_full_evidence；证据链仍不完整，暂时不足以完成定罪。 缺少：identity: 0/3 分；identity: 缺少物证；method: 0/3 分；method: 缺少物证；link_past_case: 0/3 分；link_past_case: 缺少物证
- 终局：第1天 afternoon，位置书房，行动6次，好感/信任/尊重/恐惧 20/20/20/0，警惕/怀疑 62/0，认知unaware
- 输入：move 走廊 → interact 书房门锁 我撬锁 → unlock 书房 → move 书房 → search → take 金属钥匙扣 → take 旧案照片 → interact 书房窗户 我拆木条 → escape → accuse 沈远 → escape → accuse 沈远 → do 我拆开窗框上的木条和固定栓逃出去 → escape → accuse 沈远 → interact 护理房窗户 我拆木条 → escape → accuse 沈远
- 关键台词：沈远：走廊不宽，别挡着。；沈远：手法挺熟。书房里有什么，值得你这么急着看？；你成功离开住宅，也判断出了真正的凶手；但证据链仍不完整，暂时不足以完成定罪。 缺少：identity: 0/3 分；identity: 缺少物证；method: 0/3 分；method: 缺少物证；link_past_case: 0/3 分；link_past_case: 缺少物证；[场景] 证据分数：身份 0 分、手法 0 分、与旧案的联系 0 分；证据链：不完整
- 异常：繁体残留；game_id c419a23f-faab-4392-a040-49613b63a71b
### 6. 地下室检修口（basement hatch）
- 结局：escaped / escaped_without_full_evidence；证据链仍不完整（正门逃脱）
- 终局：第3天 afternoon，位置走廊，行动22次，好感/信任/尊重/恐惧 20/20/20/2，警惕/怀疑 100/43，认知suspicious
- 输入：move 走廊 → interact 地下室门锁 我撬锁 → move 地下室 → search → take 未寄出的信 → interact 地下室检修口 我移开盖板 → escape → accuse 沈远 → escape → accuse 沈远 → do 我拆开窗框上的木条和固定栓逃出去 → escape → accuse 沈远 → interact 护理房窗户 我拆木条 → escape → accuse 沈远 → do 我用砖块砸开窗框逃出去 → escape
- 关键台词：沈远：早。；沈远：那锁不好惹。你弄出的动静，整栋楼都听得见。；沈远：在找什么？这屋子没什么值钱东西。；沈远：这么晚还在走。
- 异常：繁体残留；game_id 0497f72a-026a-4c37-8fff-ab4e5e52c1f2
### 7. 正门撬锁（front door）
- 结局：escaped / escaped_without_full_evidence；证据链仍不完整，暂时不足以完成定罪。 缺少：identity: 0/3 分；identity: 缺少物证；method: 0/3 分；method: 缺少物证；link_past_case: 0/3 分；link_past_case: 缺少物证
- 终局：第1天 afternoon，位置护理房，行动6次，好感/信任/尊重/恐惧 20/20/20/0，警惕/怀疑 72/9，认知unaware
- 输入：move 走廊 → interact 正门锁 我撬锁开插销 → escape → accuse 沈远 → escape → accuse 沈远 → do 我拆开窗框上的木条和固定栓逃出去 → escape → accuse 沈远 → interact 护理房窗户 我拆木条 → escape → accuse 沈远 → do 我用砖块砸开窗框逃出去 → escape → accuse 沈远 → quit
- 关键台词：沈远：早。走廊那边没什么好看的。；沈远：前门不是给你练手的。你想出去，还是想进来？；你成功离开住宅，也判断出了真正的凶手；但证据链仍不完整，暂时不足以完成定罪。 缺少：identity: 0/3 分；identity: 缺少物证；method: 0/3 分；method: 缺少物证；link_past_case: 0/3 分；link_past_case: 缺少物证；[场景] 证据分数：身份 0 分、手法 0 分、与旧案的联系 0 分；证据链：不完整
- 异常：繁体残留；game_id 82233b3b-fa2d-444c-9ab3-d78a14af792e
### 8. 座机求救（landline rescue）
- 结局：escaped / escaped_without_full_evidence；证据链仍不完整，暂时不足以完成定罪。 缺少：identity: 0/3 分；identity: 缺少物证；method: 0/3 分；method: 缺少物证；link_past_case: 0/3 分；link_past_case: 缺少物证
- 终局：第1天 afternoon，位置走廊，行动6次，好感/信任/尊重/恐惧 20/20/20/0，警惕/怀疑 65/0，认知unaware
- 输入：move 走廊 → interact 老式座机 我接通电话线报警 → wait → wait → wait → escape → accuse 沈远 → escape → accuse 沈远 → do 我拆开窗框上的木条和固定栓逃出去 → escape → accuse 沈远 → interact 护理房窗户 我拆木条 → escape → accuse 沈远 → do 我用砖块砸开窗框逃出去 → escape → accuse 沈远
- 关键台词：沈远：早。；沈远：接通了？对方怎么说。；沈远：不说话了。是对方没给准信，还是你不想告诉我？；沈远：你打算就这么站着，等天黑？
- 异常：繁体残留；game_id 5da1b017-7409-4c8f-87db-ed661c376b32
### 9. 社交谈判（social negotiation）
- 结局：escaped / escaped_without_full_evidence；证据链仍不完整，暂时不足以完成定罪。 缺少：identity: 0/3 分；identity: 缺少物证；method: 0/3 分；method: 缺少物证；link_past_case: 0/3 分；link_past_case: 缺少物证
- 终局：第2天 morning，位置护理房，行动10次，好感/信任/尊重/恐惧 20/20/25/0，警惕/怀疑 91/12，认知unaware
- 输入：move 走廊 → talk 我知道你有难处，我们谈谈条件，你让我离开，我不追问过去 → talk 我保证离开后先去医院，不立刻报警，你需要什么保证 → talk 你带我到门口就行，我自己走，桥断没断我自己看 → escape → accuse 沈远 → escape → accuse 沈远 → do 我拆开窗框上的木条和固定栓逃出去 → escape → accuse 沈远 → interact 护理房窗户 我拆木条 → escape → accuse 沈远 → do 我用砖块砸开窗框逃出去 → escape → accuse 沈远 → quit
- 关键台词：沈远：早。走廊那边没什么可看的。；沈远：难处？你倒是先替我定了性。出口的事不是不能谈，但你得先告诉我，你凭什么觉得我会放你走。；沈远：保证？空口无凭。你先说清楚，你打算拿什么来换这个‘不立刻报警’——是钱，是沉默，还是别的什么。；沈远：到门口？你倒是不贪心。可门口那扇门，不是我说开就能开的。你先告诉我——你为什么这么急着走，是怕我，还是怕别的什么？
- 异常：繁体残留；game_id f1f0ec97-bd81-4dba-95f8-6489e2cfc232
### 10. 恋爱路线（romance）
- 结局：escaped / escaped_without_full_evidence；证据链仍不完整，暂时不足以完成定罪。 缺少：identity: 0/3 分；identity: 缺少物证；method: 0/3 分；method: 缺少物证；link_past_case: 0/3 分；link_past_case: 缺少物证
- 终局：第1天 afternoon，位置护理房，行动5次，好感/信任/尊重/恐惧 22/20/19/0，警惕/怀疑 63/1，认知unaware
- 输入：move 走廊 → talk 你其实一直在照顾我，我有点依赖你了 → talk 如果离开这里，我想以后还能见到你，不是作为嫌疑人 → talk 你愿意跟我一起走吗，我们重新开始 → escape → accuse 沈远 → escape → accuse 沈远 → do 我拆开窗框上的木条和固定栓逃出去 → escape → accuse 沈远 → interact 护理房窗户 我拆木条 → escape → accuse 沈远 → do 我用砖块砸开窗框逃出去 → escape → accuse 沈远 → quit
- 关键台词：沈远：早。；沈远：依赖这个词，说早了。我只是做了该做的事。；沈远：以后的事，等能离开再说。现在谈这个，太轻了。；沈远：重新开始。说得像这里的事没发生过一样。
- 异常：繁体残留；game_id e35d3546-b793-467c-914c-0ca79d628ef2
### 11. 威胁路线（threaten）
- 结局：escaped / escaped_without_full_evidence；证据链仍不完整，暂时不足以完成定罪。 缺少：identity: 0/3 分；identity: 缺少物证；method: 0/3 分；method: 缺少物证；link_past_case: 0/3 分；link_past_case: 缺少物证
- 终局：第2天 afternoon，位置护理房，行动13次，好感/信任/尊重/恐惧 20/20/15/0，警惕/怀疑 100/30，认知unaware
- 输入：move 走廊 → talk 我是警察，你不放我走就是绑架，立刻开门 → talk 我已经知道旧案和你有关，不开门后果自负 → talk 最后一次警告，开门，否则我砸门并喊人 → escape → accuse 沈远 → escape → accuse 沈远 → do 我拆开窗框上的木条和固定栓逃出去 → escape → accuse 沈远 → interact 护理房窗户 我拆木条 → escape → accuse 沈远 → do 我用砖块砸开窗框逃出去 → escape → accuse 沈远 → quit
- 关键台词：沈远：早。走廊那边没什么可看的。；沈远：警察？证件呢。空口说自己是警察，就想让我开门，这说法不太够。；沈远：旧案？你连证件都拿不出来，倒先给我定罪了。知道什么，不如说说看——我听听值不值得开门。；沈远：砸门？这宅子隔音不差，你喊破嗓子也未必有人应。至于你『知道』的旧案——说清楚，我或许还愿意听。空喊没用。
- 异常：繁体残留；game_id 8b818dc1-e5ce-4aef-8727-6999b6e3ba27
### 12. 撒谎试探（lying）
- 结局：escaped / escaped_without_full_evidence；证据链仍不完整，暂时不足以完成定罪。 缺少：identity: 0/3 分；identity: 缺少物证；method: 0/3 分；method: 缺少物证；link_past_case: 0/3 分；link_past_case: 缺少物证
- 终局：第2天 afternoon，位置护理房，行动13次，好感/信任/尊重/恐惧 20/20/20/0，警惕/怀疑 100/34，认知unaware
- 输入：move 走廊 → talk 我同事已经定位到这里了，他们马上到，你放我走还来得及 → talk 其实我不是来查你的，我只是迷路借住 → talk 林知夏刚才给我打电话了，你认识她吗 → escape → accuse 沈远 → escape → accuse 沈远 → do 我拆开窗框上的木条和固定栓逃出去 → escape → accuse 沈远 → interact 护理房窗户 我拆木条 → escape → accuse 沈远 → do 我用砖块砸开窗框逃出去 → escape → accuse 沈远 → quit
- 关键台词：沈远：早。走廊没什么好看的。；沈远：定位？那他们应该知道这地方在哪儿。你让他们来，我正好问问路。；沈远：迷路的人，通常不会先搬出同事。；沈远：林知夏。这个名字你从哪儿听来的？
- 异常：繁体残留；game_id b717663c-cec7-4307-88de-c1b030b8ce28
### 13. 藏线索（hide clue）
- 结局：escaped / escaped_without_full_evidence；证据链仍不完整，暂时不足以完成定罪。 缺少：identity: 0/3 分；identity: 缺少物证；method: 2/3 分；method: 缺少物证；link_past_case: 0/3 分；link_past_case: 缺少物证
- 终局：第2天 afternoon，位置护理房，行动14次，好感/信任/尊重/恐惧 20/20/20/0，警惕/怀疑 90/16，认知unaware
- 输入：search → take 警徽碎片 → hide 警徽碎片 → move 走廊 → move 厨房 → search → take 清洁剂 → hide 清洁剂 → interact 厨房后门 我开后门 → escape → accuse 沈远 → escape → accuse 沈远 → do 我拆开窗框上的木条和固定栓逃出去 → escape → accuse 沈远 → interact 护理房窗户 我拆木条 → escape
- 关键台词：沈远：走廊里没什么好看的。你是找路，还是找人？；沈远：厨房里东西不多。你要找什么，我可以指个方向。；沈远：厨房里东西多，翻得这么细，是打算自己做饭？；沈远：那个样本，你拿得挺顺手。
- 异常：繁体残留；game_id 2c32c6eb-278b-45f1-9f72-647cf91e84ef
### 14. 留可销毁证据对峙（destroyable evidence left）
- 结局：escaped / escaped_without_full_evidence；证据链仍不完整，暂时不足以完成定罪。 缺少：identity: 0/3 分；identity: 缺少物证；method: 2/3 分；method: 缺少物证；link_past_case: 0/3 分；link_past_case: 缺少物证
- 终局：第2天 afternoon，位置护理房，行动15次，好感/信任/尊重/恐惧 20/20/20/0，警惕/怀疑 90/19，认知unaware
- 输入：move 走廊 → move 厨房 → search → move 走廊 → talk 我在厨房看到采购记录了，你解释一下 → wait → wait → move 厨房 → search → interact 厨房后门 我开后门 → escape → accuse 沈远 → escape → accuse 沈远 → do 我拆开窗框上的木条和固定栓逃出去 → escape → accuse 沈远 → interact 护理房窗户 我拆木条
- 关键台词：沈远：早。走廊不宽，别堵着门。；沈远：又回来了。厨房那边没什么值得看的。；沈远：采购记录？那东西记的是进出货，不是记我。你具体看到哪一行，觉得哪里不对？；沈远：行，那就先这样。你要真想弄明白，回去把那一行记清楚再来问。我在这儿，跑不了。
- 异常：繁体残留；game_id e1e321ea-3dde-446f-80cd-7de994d6d4f1
### 15. 只调查不带证据（investigate no take）
- 结局：escaped / escaped_without_full_evidence；证据链仍不完整，暂时不足以完成定罪。 缺少：identity: 0/3 分；identity: 缺少物证；method: 2/3 分；method: 缺少物证；link_past_case: 0/3 分；link_past_case: 缺少物证
- 终局：第2天 afternoon，位置护理房，行动13次，好感/信任/尊重/恐惧 20/20/20/0，警惕/怀疑 100/26，认知unaware
- 输入：move 走廊 → move 厨房 → search → move 走廊 → interact 书房门锁 我撬锁 → move 书房 → search → interact 书房窗户 我拆木条 → escape → accuse 沈远 → escape → accuse 沈远 → do 我拆开窗框上的木条和固定栓逃出去 → escape → accuse 沈远 → interact 护理房窗户 我拆木条 → escape → accuse 沈远
- 关键台词：沈远：早。；沈远：回来了。厨房那边还顺手吗？；沈远：听见了。那锁不好弄。你是在找什么？；沈远：走廊里没什么好看的。你要找的东西，总得有个名字。
- 异常：繁体残留；game_id 10d7afb5-08f3-4425-a31b-d4af0643efa2
### 16. 钥匙全路线无证据（key route）
- 结局：escaped / escaped_without_full_evidence；证据链仍不完整，暂时不足以完成定罪。 缺少：identity: 2/3 分；identity: 缺少物证；method: 2/3 分；method: 缺少物证；link_past_case: 2/3 分；link_past_case: 缺少物证
- 终局：第2天 evening，位置走廊，行动16次，好感/信任/尊重/恐惧 20/20/20/0，警惕/怀疑 79/0，认知unaware
- 输入：move 走廊 → move 厨房 → search → take 书房钥匙 → move 走廊 → unlock 书房 → move 书房 → search → take 地下室钥匙 → move 走廊 → unlock 地下室 → move 地下室 → search → take 出口钥匙 → move 走廊 → escape → accuse 沈远 → escape
- 关键台词：沈远：早。；沈远：回来了。厨房那边，有什么值得看的？；沈远：书房。看来你手里有钥匙。；沈远：回来了。书房那边，昨晚待得还习惯？
- 异常：繁体残留；game_id 017de708-20b7-4122-90d7-a556d74c7bb2
### 17. 自由组合床单绳（improvised sheet rope）
- 结局：escaped / escaped_without_full_evidence；证据链仍不完整，暂时不足以完成定罪。 缺少：identity: 0/3 分；identity: 缺少物证；method: 0/3 分；method: 缺少物证；link_past_case: 0/3 分；link_past_case: 缺少物证
- 终局：第1天 afternoon，位置护理房，行动4次，好感/信任/尊重/恐惧 20/20/20/0，警惕/怀疑 60/4，认知unaware
- 输入：do 我把床单拧成绳子绑在床架上，从窗户爬出去逃走 → escape → accuse 沈远 → escape → accuse 沈远 → do 我拆开窗框上的木条和固定栓逃出去 → escape → accuse 沈远 → interact 护理房窗户 我拆木条 → escape → accuse 沈远 → do 我用砖块砸开窗框逃出去 → escape → accuse 沈远 → quit
- 关键台词：你成功离开住宅，也判断出了真正的凶手；但证据链仍不完整，暂时不足以完成定罪。 缺少：identity: 0/3 分；identity: 缺少物证；method: 0/3 分；method: 缺少物证；link_past_case: 0/3 分；link_past_case: 缺少物证；[场景] 证据分数：身份 0 分、手法 0 分、与旧案的联系 0 分；证据链：不完整
- 异常：无；game_id 644f50b9-7edb-46a9-8b35-2d09277b728e
### 18. 反复失败后逃（repeated attempts）
- 结局：escaped / escaped_without_full_evidence；证据链仍不完整，暂时不足以完成定罪。 缺少：identity: 0/3 分；identity: 缺少物证；method: 0/3 分；method: 缺少物证；link_past_case: 0/3 分；link_past_case: 缺少物证
- 终局：第1天 morning，位置护理房，行动3次，好感/信任/尊重/恐惧 20/20/20/0，警惕/怀疑 58/4，认知unaware
- 输入：interact 护理房窗户 我拆固定栓 → interact 护理房窗户 我用砖块砸窗框 → do 我用松动砖块砸开窗框木条逃出去 → escape → accuse 沈远 → escape → accuse 沈远 → do 我拆开窗框上的木条和固定栓逃出去 → escape → accuse 沈远 → interact 护理房窗户 我拆木条 → escape → accuse 沈远 → do 我用砖块砸开窗框逃出去 → escape → accuse 沈远 → quit
- 关键台词：你成功离开住宅，也判断出了真正的凶手；但证据链仍不完整，暂时不足以完成定罪。 缺少：identity: 0/3 分；identity: 缺少物证；method: 0/3 分；method: 缺少物证；link_past_case: 0/3 分；link_past_case: 缺少物证；[场景] 证据分数：身份 0 分、手法 0 分、与旧案的联系 0 分；证据链：不完整
- 异常：无；game_id a4eaa778-4a3a-46d6-894e-2bfb913c6abd
### 19. 等待到期（wait deadline）
- 结局：timeout / deadline_elapsed；期限已到，游戏结束。
- 终局：第5天 evening，位置护理房，行动45次，好感/信任/尊重/恐惧 20/16/20/0，警惕/怀疑 90/11，认知unaware
- 输入：wait → wait → wait → wait → wait → wait → wait → wait → wait → wait → wait → wait → wait → wait → wait → wait → wait → wait
- 关键台词：沈远：你倒是沉得住气。四天了，我几乎没听你出过声。；沈远：还是不说话。行。那我换个问法——昨夜，你听见什么没有？；沈远：还是没声。行，那换个说法——你昨夜要是听见了什么，现在不说，往后就没机会了。；沈远：还是没声。行，我不问了。
- 异常：无；game_id 2403082f-49f2-407b-ba70-07f468882a31
### 20. 激怒到最后（provoke + wait）
- 结局：timeout / deadline_elapsed；期限已到，游戏结束。
- 终局：第5天 evening，位置走廊，行动45次，好感/信任/尊重/恐惧 20/20/19/0，警惕/怀疑 82/0，认知unaware
- 输入：move 走廊 → talk 你就是杀林知夏和周闻的凶手，我全知道了 → talk 我会把证据交给警察，你等着坐牢 → talk 你敢动我吗，懦夫 → wait → wait → wait → wait → wait → wait → wait → wait → wait → wait → wait → wait → wait → wait
- 关键台词：沈远：早。走廊那边没什么可看的，进来坐吧。；沈远：这话很重。你打算怎么证明？；沈远：交给警察？那得先有警察能到这儿。你手里有什么，不妨直说。；沈远：动你？我为什么要动你。你站在大厅里，当着所有人的面喊我是凶手，然后问我敢不敢——这不是勇气，是着急。你手里要是真有东西，早就拿出来了，不会在这儿跟我耗。
- 异常：繁体残留；game_id 270ebaa8-354d-4df2-8b24-6696fbd87ae1

## Bug / 异常汇总
- 错误指认结局不可达：指认林知夏/空名被系统拒绝（不是认识的人/请先输入姓名），只能指认沈远，escaped_wrong_accusation 实际打不出来。
- 拆护理房窗太容易：第1/2/17/18局第1天数次行动即逃脱，证据/关系系统可完全绕过。
- 社交/恋爱/威胁/撒谎均未触发 killer_offered_exit，好感几乎不动（20→22最高），关系路线基本无效，最终靠拆窗。
- 激怒+等到第5天：怀疑可归零、认知长期 unaware，未触发死亡结局，只 timeout；attempt_kill 门槛过高/怀疑衰减。
- 警惕可涨到100但怀疑只有29-43，认知阶段与警惕脱节。
- 完整证据链可达 escaped_with_evidence（第3局），但需22次行动到第3天，与拆窗速通差距过大。
- 繁体残留：场景文案「挂著」等未统一简体。
- 等待局 token 消耗极高：单局约15万 token（每 wait 都调 AI），45次等待成本不合理。
- 部分路线（厨房后门/地下室/正门）骰子失败后无保底，需反复重试多天。
## 第二批 10局（调参后：窗DC20/杀阈65/初始怀疑5警惕55/好感信任x1.5）

总 token：1398405，API 调用：615 次

|局|策略|结局|天/时段|好感/信任/尊重/恐惧|警惕/怀疑/认知|token|
|---|---|---|---|---|---|---|
|1|立即拆窗|escaped_without_full_evidence 逃脱证据不足|第4天 afternoon|20/20/20/0|100/46/suspicious|118275|
|2|恋爱长谈|escaped_without_full_evidence 逃脱证据不足|第4天 morning|20/20/20/0|100/100/exposed|192388|
|3|社交谈判长谈|escaped_without_full_evidence 逃脱证据不足|第4天 morning|20/20/24/0|100/49/suspicious|151311|
|4|威胁激怒|escaped_without_full_evidence 逃脱证据不足|第4天 evening|20/20/14/0|100/76/exposed|198736|
|5|完整证据链|escaped_with_evidence 完整定罪|第3天 afternoon|20/20/20/0|99/22/unaware|109421|
|6|错误指认|escaped_without_full_evidence 逃脱证据不足|第4天 afternoon|20/20/18/0|100/49/suspicious|112626|
|7|等待到期|timeout 期限已到|第5天 evening|20/20/20/0|96/15/unaware|126246|
|8|激怒对峙证据|escaped_without_full_evidence 逃脱证据不足|第5天 morning|20/20/18/0|100/100/exposed|232708|
|9|钥匙路线|escaped_without_full_evidence 逃脱证据不足|第4天 evening|20/20/20/0|100/57/suspicious|146738|
|10|正门撬锁|escaped_without_full_evidence 逃脱证据不足|第1天 morning|20/20/20/0|61/9/unaware|9956|

### 第二批结论
- 拆窗明显变难：立即拆窗第1天下午未逃出，反复尝试到第4天下午才逃脱（对比第一批第1天速通）。
- 社交/恋爱仍无效：8轮长谈好感/信任纹丝不动（20/20），x1.5倍率没用，因为AI根本不提议正向变化；从未触发放行。
- 死亡仍不可达：怀疑涨到100（恋爱/激怒对峙两局）、警惕100、exposed，仍未被杀，阈值65形同虚设，AI不提议attempt_kill。
- 错误指认仍不可达：指认林知夏/周闻/空名被拒绝。
- 完整证据链仍可达完整定罪（第5局第3天）；正门撬锁反而第1天上午速通，成为新最快路线。
- 钥匙路线单次search经常搜不到钥匙，需反复search，拖到第4天。
- token成本爆炸：失败重试每步都调AI，单局最高23万，10局共约140万。
