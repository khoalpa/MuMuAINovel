import { Select } from 'antd';
import { getLanguage, setLanguage, type Language } from './runtime';
export default function LanguagePicker() {
  const language = getLanguage();
  const label = {'vi-VN':'Ngôn ngữ giao diện','en-US':'Interface language','zh-CN':'界面语言'}[language];
  const confirmText = {'vi-VN':'Đổi ngôn ngữ sẽ tải lại trang. Hãy lưu nội dung đang sửa trước khi tiếp tục.','en-US':'Changing language reloads the page. Save your edits before continuing.','zh-CN':'切换语言将重新加载页面，请先保存修改。'}[language];
  return <div style={{position:'fixed',right:16,bottom:16,zIndex:1100}}>
    <Select<Language> aria-label={label} value={language} options={[
      { value:'vi-VN',label:'Tiếng Việt' },{value:'en-US',label:'English'},{value:'zh-CN',label:'简体中文'}
    ]} onChange={next=>{if(next!==language && window.confirm(confirmText)) setLanguage(next)}} style={{minWidth:122}} />
  </div>;
}
